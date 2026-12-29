"""Хранилище правил эксперта (#190, спека #187, ADR 0007): правила и версии наборов агентов.

Правило (expert_rules) не правится: уточнение и сведение заводят новое, а прежние уходят из набора новой версией.
Версия набора (expert_rule_sets) хранит состав номерами правил и прежнюю версию; действующая у агента одна. Согласование
выпускает новую версию поверх действующей (номер: следующий у агента), откат делает действующей прежнюю (её номер
прежний). Нет действующей версии: версия 0, правил нет. Действующих правил у агента не больше LIMIT: согласование
сверх потолка отказывает и ждёт предложения свести правила. Новая версия действует для новых вызовов агента; прошлые
решения не пересчитываются ни при согласовании, ни при откате (решение владельца 12.11).

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля: изоляция тестов держится на подмене
этого атрибута.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from psycopg.rows import dict_row

from oiltech_digest import expert_rules
from oiltech_digest.db import connection

_RULE_FIELDS = ("id", "agent", "step", "category", "topic", "text", "replaces", "event_ids", "quote", "action_id",
                "approved_by", "created_at")


class RulesRefused(Exception):
    """Набор правил не изменён: причина словами для журнала и ответа администратору (409)."""


def _lock(conn, agent: str) -> None:
    """Замок набора агента до конца транзакции: два согласования одного агента не выпустят одну версию дважды."""
    conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"expert_rules:{agent}",))


def current_set(agent: str, *, conn=None) -> dict[str, Any] | None:
    """Действующая версия набора агента с правилами в порядке состава; None: версия 0, правил нет."""
    if conn is None:
        with connection.get_connection() as own:
            return current_set(agent, conn=own)
    cur = conn.cursor(row_factory=dict_row)
    row = cur.execute("SELECT * FROM expert_rule_sets WHERE agent = %s AND current", (agent,)).fetchone()
    if row is None:
        return None
    rules = rules_by_ids(row["rule_ids"], conn=conn)
    return {**row, "rules": [rules[int(one)] for one in row["rule_ids"] if int(one) in rules]}


def current_sets() -> dict[str, dict[str, Any]]:
    """Действующие наборы всех агентов: агент → набор (у агента без правил строки нет)."""
    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            "SELECT * FROM expert_rule_sets WHERE current ORDER BY agent").fetchall()
        rules = rules_by_ids([one for row in rows for one in row["rule_ids"]], conn=conn)
    return {row["agent"]: {**row, "rules": [rules[int(one)] for one in row["rule_ids"] if int(one) in rules]}
            for row in rows}


def rules_by_ids(rule_ids: Sequence[int], *, conn=None) -> dict[int, dict[str, Any]]:
    ids = sorted({int(one) for one in rule_ids})
    if not ids:
        return {}
    if conn is None:
        with connection.get_connection() as own:
            return rules_by_ids(ids, conn=own)
    rows = conn.cursor(row_factory=dict_row).execute(
        f"SELECT {', '.join(_RULE_FIELDS)} FROM expert_rules WHERE id = ANY(%s)", (ids,)).fetchall()
    return {int(row["id"]): row for row in rows}


def payload_block(agent: str) -> dict[str, Any]:
    """Блок задачи агента: действующий набор (версия и правила) и настройка контура «правило эксперта главнее
    основной инструкции»."""
    from oiltech_digest import feedback_settings

    priority = bool(feedback_settings.current()["expert_rule_priority"])
    found = current_set(agent)
    if found is None:
        return expert_rules.block(agent, 0, [], priority=priority)
    return expert_rules.block(agent, int(found["version"]), found["rules"], priority=priority)


def known_version(agent: str, value: Any) -> int | None:
    """Номер версии набора из итога воркера (недоверенный ввод): такая версия у агента есть (0: без правил); иначе
    None."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    if number == 0:
        return 0
    if number < 0:
        return None
    with connection.get_connection() as conn:
        row = conn.execute("SELECT 1 FROM expert_rule_sets WHERE agent = %s AND version = %s",
                           (agent, number)).fetchone()
    return number if row else None


def set_by_id(set_id: int) -> dict[str, Any] | None:
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute("SELECT * FROM expert_rule_sets WHERE id = %s",
                                                         (int(set_id),)).fetchone()


def set_of_action(action_id: int, *, conn=None) -> dict[str, Any] | None:
    """Версия набора, которую выпустило согласование предложения."""
    sql = "SELECT * FROM expert_rule_sets WHERE action_id = %s ORDER BY id DESC LIMIT 1"
    if conn is not None:
        return conn.cursor(row_factory=dict_row).execute(sql, (int(action_id),)).fetchone()
    with connection.get_connection() as own:
        return own.cursor(row_factory=dict_row).execute(sql, (int(action_id),)).fetchone()


def rule_of_action(action_id: int, *, conn) -> int | None:
    """Правило, которое выпустило последнее согласование предложения; у «снять» своего правила нет: None."""
    row = conn.execute("SELECT max(id) FROM expert_rules WHERE action_id = %s", (int(action_id),)).fetchone()
    return int(row[0]) if row and row[0] is not None else None


def apply_rule(rule: dict[str, Any], *, replaces: Sequence[int], action_id: int | None, event_ids: Sequence[int],
               quote: str | None, author: str | None, user_id: int | None, conn) -> dict[str, Any]:
    """Согласованное правило: новая версия набора агента поверх действующей, внутри транзакции вызывающего (её коммитит
    он). replaces: правила, которые новое уточняет или сводит; их в действующем наборе может уже не быть (откат, другое
    согласование): тогда отказ. Сверх LIMIT действующих правил: отказ. Номер нового правила и новой версии."""
    agent = rule["agent"]
    _lock(conn, agent)
    current = current_set(agent, conn=conn)
    rule_ids = [int(one) for one in (current or {}).get("rule_ids") or []]
    gone = [int(one) for one in replaces if int(one) not in rule_ids]
    if gone:
        raise RulesRefused("правило №" + ", №".join(map(str, gone)) + " уже не действует: набор сменился после "
                           "предложения, нужно новое предложение")
    kept = [one for one in rule_ids if one not in {int(value) for value in replaces}]
    if len(kept) + 1 > expert_rules.LIMIT:
        raise RulesRefused(f"у агента {expert_rules.agent_label(agent)} будет {len(kept) + 1} действующих правил, "
                           f"а можно не больше {expert_rules.LIMIT}: сначала сведите похожие правила в одно")
    rule_id = int(conn.execute(
        "INSERT INTO expert_rules (agent, step, category, topic, text, replaces, event_ids, quote, action_id,"
        " approved_by, user_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (agent, rule["step"], rule.get("category"), rule.get("topic"), rule["text"],
         sorted({int(one) for one in replaces}), sorted({int(one) for one in event_ids}), quote, action_id, author,
         user_id)).fetchone()[0])
    return {"rule_id": rule_id, **_issue(agent, current, [*kept, rule_id], action_id=action_id, author=author,
                                         user_id=user_id, conn=conn)}


def _issue(agent: str, current: dict[str, Any] | None, rule_ids: Sequence[int], *, action_id: int | None,
           author: str | None, user_id: int | None, conn) -> dict[str, Any]:
    """Новая версия набора агента поверх действующей, под замком агента. Правила об одном вместе не действуют: версия,
    где добавленное правило спорит с другим, не выпускается, какой бы путь к ней ни привёл."""
    _refuse_clash(agent, (current or {}).get("rule_ids") or [], rule_ids, conn=conn)
    number = int(conn.execute("SELECT COALESCE(max(version), 0) + 1 FROM expert_rule_sets WHERE agent = %s",
                              (agent,)).fetchone()[0])
    if current is not None:
        conn.execute("UPDATE expert_rule_sets SET current = FALSE WHERE id = %s", (current["id"],))
    set_id = int(conn.execute(
        "INSERT INTO expert_rule_sets (agent, version, rule_ids, previous_id, current, action_id, author, user_id)"
        " VALUES (%s, %s, %s, %s, TRUE, %s, %s, %s) RETURNING id",
        (agent, number, [int(one) for one in rule_ids], (current or {}).get("id"), action_id, author,
         user_id)).fetchone()[0])
    return {"set_id": set_id, "version": number, "previous_version": int(current["version"]) if current else 0}


def _refuse_clash(agent: str, before: Sequence[int], after: Sequence[int], *, conn) -> None:
    from oiltech_digest.expert_rule_kin import Kin

    added = [int(one) for one in after if int(one) not in {int(value) for value in before}]
    if not added:
        return
    cur = conn.cursor(row_factory=dict_row)
    rules = {int(row["id"]): row for row in cur.execute(
        f"SELECT {', '.join(_RULE_FIELDS)} FROM expert_rules WHERE agent = %s", (agent,)).fetchall()}
    carries = {int(row["id"]): row["carries"] for row in cur.execute(
        "SELECT id, details->'carries' AS carries FROM feedback_actions WHERE kind = 'rule_proposal'"
        " AND jsonb_typeof(details->'carries') = 'array'").fetchall()}
    kin = Kin(rules.values(), carries)
    for one in added:
        for other in (int(value) for value in after if int(value) != one):
            if kin.is_same(one, other):
                raise RulesRefused(f"такое же правило уже действует: «{rules[other]['text']}»")
            if kin.clash(one, other):
                raise RulesRefused(f"об этом же уже действует «{rules[other]['text']}»: сначала уберите его в «Истории "
                                   "правил»")


def reissue(agent: str, *, drop: Sequence[int], add: Sequence[int], action_id: int | None, author: str | None,
            user_id: int | None, conn) -> dict[str, Any]:
    """Другой состав набора без новых правил: drop выходят, прежние правила add снова действуют; новая версия, внутри
    транзакции вызывающего. Правила drop уже нет в наборе или их стало бы больше LIMIT: отказ."""
    _lock(conn, agent)
    current = current_set(agent, conn=conn)
    now = [int(one) for one in (current or {}).get("rule_ids") or []]
    if any(int(one) not in now for one in drop):
        raise RulesRefused("правило уже не действует: набор сменился, обновите экран")
    back = [int(one) for one in add if int(one) not in now]
    rule_ids = [one for one in now if one not in {int(value) for value in drop}] + back
    if len(rule_ids) > max(expert_rules.LIMIT, len(now) - len(drop)):
        raise RulesRefused(f"у агента {expert_rules.agent_label(agent)} уже {len(now)} действующих правил, а можно не "
                           f"больше {expert_rules.LIMIT}: сначала уберите лишнее")
    return _issue(agent, current, rule_ids, action_id=action_id, author=author, user_id=user_id, conn=conn)


def remove_rules(agent: str, rule_ids: Sequence[int], *, action_id: int | None, author: str | None,
                 user_id: int | None, conn) -> dict[str, Any]:
    """Согласованное «снять правило»: новая версия набора агента без этих правил, внутри транзакции вызывающего.
    Правила уже нет в действующем наборе (откат, другое согласование): отказ."""
    _lock(conn, agent)
    current = current_set(agent, conn=conn)
    rule_ids_now = [int(one) for one in (current or {}).get("rule_ids") or []]
    gone = [int(one) for one in rule_ids if int(one) not in rule_ids_now]
    if gone or not rule_ids:
        raise RulesRefused("правило №" + ", №".join(map(str, gone)) + " уже не действует: набор сменился после "
                           "предложения, нужно новое предложение")
    kept = [one for one in rule_ids_now if one not in {int(value) for value in rule_ids}]
    return {"rule_id": None, "removed": sorted({int(one) for one in rule_ids}),
            **_issue(agent, current, kept, action_id=action_id, author=author, user_id=user_id, conn=conn)}


def settle_proposals(before: Sequence[int], after: Sequence[int], *, conn) -> None:
    """Статус предложений вслед за их правилами, когда состав набора сменило не согласование: правило вышло из набора
    (было среди before, нет среди after), предложение «отменено»; вернулось, «применено», даже если согласование до того
    брали назад (откат вернул набор, где оно было). Внутри транзакции вызывающего."""
    was, now = {int(one) for one in before}, {int(one) for one in after}
    steps = ((was - now, "status = 'applied'", "undone"), (now - was, "status <> 'applied'", "applied"))
    for rule_ids, wanted, new in steps:
        conn.execute(f"UPDATE feedback_actions SET status = %s, updated_at = now() WHERE kind = 'rule_proposal'"
                     f" AND {wanted} AND id IN (SELECT action_id FROM expert_rules WHERE id = ANY(%s))",
                     (new, sorted(rule_ids)))


def lineage(set_id: int, *, conn=None) -> list[dict[str, Any]]:
    """Версия набора и все, что действовали до неё, по цепочке «прежняя версия»: от этой к первой."""
    if conn is None:
        with connection.get_connection() as own:
            return lineage(set_id, conn=own)
    return conn.cursor(row_factory=dict_row).execute(
        """
        WITH RECURSIVE chain AS (
            SELECT s.*, 0 AS depth FROM expert_rule_sets s WHERE s.id = %s
            UNION ALL
            SELECT p.*, c.depth + 1 FROM expert_rule_sets p JOIN chain c ON p.id = c.previous_id WHERE c.depth < 1000)
        SELECT * FROM chain ORDER BY depth
        """, (int(set_id),)).fetchall()


def rollback(set_id: int, *, conn, steps: int = 1) -> dict[str, Any]:
    """Откат: действующей снова становится версия, которая действовала до этой (steps: на столько версий назад по
    цепочке; дальше первой: версия 0, правил нет). Откатить можно только действующую версию. Снятые версии (номер и
    предложение, которое каждую выпустило) в итоге. Внутри транзакции вызывающего."""
    row = conn.cursor(row_factory=dict_row).execute("SELECT * FROM expert_rule_sets WHERE id = %s",
                                                    (int(set_id),)).fetchone()
    if row is None:
        raise RulesRefused(f"версии набора №{int(set_id)} нет")
    _lock(conn, row["agent"])
    row = conn.cursor(row_factory=dict_row).execute("SELECT * FROM expert_rule_sets WHERE id = %s FOR UPDATE",
                                                    (int(set_id),)).fetchone()
    if not row["current"]:
        current = current_set(row["agent"], conn=conn)
        raise RulesRefused(f"откатить можно только действующую версию набора: сейчас действует версия "
                           f"{int(current['version']) if current else 0}, а не {int(row['version'])}")
    chain = lineage(int(row["id"]), conn=conn)
    steps = max(1, int(steps))
    undone, previous = chain[:steps], chain[steps] if len(chain) > steps else None
    conn.execute("UPDATE expert_rule_sets SET current = FALSE WHERE id = %s", (row["id"],))
    if previous is not None:
        conn.execute("UPDATE expert_rule_sets SET current = TRUE WHERE id = %s", (previous["id"],))
    return {"agent": row["agent"], "from_version": int(row["version"]),
            "to_version": int(previous["version"]) if previous else 0,
            "undone": [{"version": int(one["version"]), "action_id": one["action_id"]} for one in undone]}


# --- История правил ------------------------------------------------------------------------------


def issued_rules() -> list[dict[str, Any]]:
    """Все правила, которые выпустило согласование, по порядку: с именем, цитатами и статусом своего предложения и
    причиной согласования словами, если её писали."""
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            f"""
            SELECT {', '.join(f'er.{field}' for field in _RULE_FIELDS)}, p.status AS proposal_status,
                   p.created_at AS proposed_at, p.details->'rule'->>'name' AS name,
                   ARRAY(SELECT jsonb_array_elements_text(COALESCE(p.details->'quotes', '[]'::jsonb))) AS quotes,
                   (SELECT d.details->>'reason' FROM feedback_actions d WHERE d.parent_id = p.id AND d.kind = 'decision'
                    ORDER BY d.id DESC LIMIT 1) AS reason
            FROM expert_rules er LEFT JOIN feedback_actions p ON p.id = er.action_id
            ORDER BY er.id
            """).fetchall()


def set_chains() -> dict[str, list[dict[str, Any]]]:
    """Версии наборов по агентам, старые первыми; у снятой откатом: когда и кем (шаг отката в пути предложения,
    которое её выпустило)."""
    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            """
            SELECT s.id, s.agent, s.version, s.rule_ids, s.previous_id, s.current, s.author, s.created_at,
                   u.created_at AS undone_at, u.author AS undone_by
            FROM expert_rule_sets s
            LEFT JOIN LATERAL (
                SELECT fa.created_at, fa.author FROM feedback_actions fa
                WHERE fa.kind = 'undo' AND fa.details->'rollback'->>'agent' = s.agent
                  AND fa.details->'rollback'->'undone' @> jsonb_build_array(jsonb_build_object('version', s.version))
                ORDER BY fa.id DESC LIMIT 1) u ON TRUE
            ORDER BY s.id
            """).fetchall()
    found: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        found.setdefault(row["agent"], []).append({**row, "id": int(row["id"]), "previous_id": int(row["previous_id"] or 0),
                                                   "rule_ids": [int(one) for one in row["rule_ids"]]})
    return found


def proposals(*statuses: str) -> list[dict[str, Any]]:
    """Предложения правил в этих статусах, старые первыми: само правило, вид, цитаты, какие прошлые продолжает."""
    with connection.get_connection() as conn:
        rows = conn.cursor(row_factory=dict_row).execute(
            "SELECT id, status, event_ids, quote, details, slice_id, author, created_at, updated_at FROM feedback_actions"
            " WHERE kind = 'rule_proposal' AND status = ANY(%s) ORDER BY id", (list(statuses),)).fetchall()
    found = []
    for row in rows:
        details = row["details"] or {}
        found.append({**row, "rule": details.get("rule") or {}, "quotes": details.get("quotes") or [],
                      "rule_kind": details.get("rule_kind") or "new", "carries": details.get("carries") or []})
    return found


def write_names(names: dict[int, str]) -> None:
    """Имена правил у их предложений (номер предложения → имя)."""
    with connection.get_connection() as conn:
        for number, name in names.items():
            conn.execute("UPDATE feedback_actions SET details = jsonb_set(details, '{rule,name}', to_jsonb(%s::text))"
                         " WHERE id = %s AND kind = 'rule_proposal'", (name, int(number)))
        conn.commit()


# --- Основание действующих правил ----------------------------------------------------------------

# Отметки, на которых стоят правила действующих наборов: свои и правил, которые правило уточнило или свело, по цепочке
# «заменяет» (смысл заменённого правила живёт в новом). Снятое правило и откатанная версия в действующий набор не
# входят: их отметки основанием не считаются.
_ACTING_BASIS_SQL = """
    WITH RECURSIVE chain AS (
        SELECT er.agent, er.event_ids, er.replaces, 0 AS depth
        FROM expert_rule_sets ers JOIN expert_rules er ON er.id = ANY(ers.rule_ids)
        WHERE ers.current AND (%(agent)s::text IS NULL OR ers.agent = %(agent)s)
        UNION ALL
        SELECT c.agent, old.event_ids, old.replaces, c.depth + 1
        FROM chain c JOIN expert_rules old ON old.id = ANY(c.replaces)
        WHERE c.depth < 100)
    SELECT DISTINCT c.agent, e.event_id
    FROM chain c CROSS JOIN LATERAL unnest(c.event_ids) AS e(event_id)
    WHERE %(ids)s::bigint[] IS NULL OR e.event_id = ANY(%(ids)s::bigint[])
    ORDER BY c.agent, e.event_id
"""


def acting_basis(*, agent: str | None = None, event_ids: Sequence[int] | None = None) -> list[tuple[str, int]]:
    """(агент, отметка) основания действующих правил: agent: только его набор; event_ids: только эти отметки."""
    ids = None if event_ids is None else sorted({int(one) for one in event_ids})
    if ids == []:
        return []
    with connection.get_connection() as conn:
        rows = conn.execute(_ACTING_BASIS_SQL, {"agent": agent, "ids": ids}).fetchall()
    return [(str(found), int(event_id)) for found, event_id in rows]

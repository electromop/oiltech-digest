"""Выборка потока для проверки набора правил агента: случайные решения агента за последнюю неделю.

Эталон ОС покрывает только размеченные людьми карточки, а набор правил меняет и остальные решения. Поэтому второй
замер: агент с новым набором на решениях потока. Ответ «без» здесь настоящее решение агента, записанное в сигнале,
поэтому модель зовётся только «с»; годится оно, только если принято действующей версией набора той же инструкцией и
справочниками (это проверяет адаптер агента по рецепту строки). Решение, которое поставил или заменил человек,
решением агента не считается (db/agent_decisions).

Кандидат выборки: ключ «flow:…», сигнал, вход агента (как у строк эталона), принятое решение агента, подпись, рецепт
решения и группа (у «Отбора» категория). sample отбирает поровну по группам и пишет в строку размер её группы в потоке:
по нему доля сдвига считается по потоку, а не по выборке.

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля.
"""

from __future__ import annotations

import random
from datetime import datetime
from typing import Any


from oiltech_digest.db import agent_decisions, connection
from oiltech_digest.feed_window import OTBOR_ACCEPT as ACCEPT

# «Отбор»: поровну принятых бизнеса, технологий, «другого» и «не брать» (иначе выборка из сотни почти вся «не брать»,
# а правило, которое срезает технологии, их бы не задело).
OTBOR_STRATA = ("business", "technology", "other", "reject")


def evenly(groups: dict[str, list[dict[str, Any]]], limit: int, *, seed: int) -> list[dict[str, Any]]:
    """Случайные строки поровну по группам: по одной из каждой группы по кругу, пока не наберётся limit (группа
    кончилась: дальше без неё). Порядок групп и строк задаёт seed: выборку проверки можно повторить."""
    chance = random.Random(seed)
    pools = {name: chance.sample(rows, len(rows)) for name, rows in groups.items() if rows}
    picked: list[dict[str, Any]] = []
    while pools and len(picked) < limit:
        for name in list(pools):
            if len(picked) >= limit:
                break
            picked.append(pools[name].pop())
            if not pools[name]:
                del pools[name]
    return picked


def sample(candidates: list[dict[str, Any]], limit: int, *, seed: int) -> list[dict[str, Any]]:
    """Строки выборки поровну по группам кандидатов; у строки размер её группы в потоке, рецепта в строке нет."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in candidates:
        groups.setdefault(row.get("stratum") or "all", []).append(row)
    sizes = {name: len(rows) for name, rows in groups.items()}
    return [{**{key: value for key, value in row.items() if key != "recipe"},
             "stratum": row.get("stratum") or "all", "stratum_size": sizes[row.get("stratum") or "all"]}
            for row in evenly(groups, limit, seed=seed)]


def otbor(since: datetime) -> list[dict[str, Any]]:
    """Кандидаты «Отбора»: решения агента с since (время задачи, которая их записала); группа: принятый бизнес,
    технология, «другое» или «не брать»."""
    found = connection.select_rows(
        f"""
        SELECT s.id AS signal_id, s.origin, s.origin_article_id, s.otbor_decision, s.signal_category, s.reject_reason,
               s.otbor_recipe AS recipe, COALESCE(s.title_ru, s.title) AS label
        FROM signals s
        JOIN background_jobs j ON j.id = (s.otbor_recipe->>'job_id')::bigint
        WHERE s.otbor_decision IS NOT NULL AND s.otbor_recipe->>'job_id' IS NOT NULL AND j.finished_at >= %s
          AND {agent_decisions.OTBOR_SQL}
        ORDER BY s.id
        """, (since,))
    rows = []
    for row in found:
        accepted = row["otbor_decision"] == ACCEPT
        stratum = (row["signal_category"] if row["signal_category"] in OTBOR_STRATA[:3] else "other") if accepted \
            else "reject"
        rows.append({"key": f"flow:{int(row['signal_id'])}", "signal_id": int(row["signal_id"]), "kind": "flow",
                     "flow": True, "stratum": stratum, "recipe": row["recipe"],
                     "ref": (f"article:{int(row['origin_article_id'])}" if row["origin"] == "feed"
                             and row["origin_article_id"] else f"signal:{int(row['signal_id'])}"),
                     "accepted": {"decision": row["otbor_decision"], "category": row["signal_category"],
                                  "reason": row["reject_reason"]}, "label": row["label"] or ""})
    return rows


def card(fields: list[str], category: str | None, since: datetime) -> list[dict[str, Any]]:
    """Кандидаты «Карточки»: карточки, заполненные агентом с since; поля шагов предложений, какими их поставил агент
    (карточка с полем человека в выборку не идёт)."""
    from oiltech_digest import feedback_changes
    from oiltech_digest.db.rule_check_rows import card_field_value

    columns = sorted({column for field in fields for column in feedback_changes.FIELDS[field].columns})
    if not columns:
        return []
    found = connection.select_rows(
        f"""
        SELECT s.id AS signal_id, COALESCE(s.title_ru, s.title) AS label, s.card_recipe AS recipe,
               {', '.join(f's.{column}' for column in columns)}
        FROM signals s
        WHERE s.card_recipe->>'filled_at' IS NOT NULL AND (s.card_recipe->>'filled_at')::timestamptz >= %s
          AND s.merged_into_signal_id IS NULL AND (%s::text IS NULL OR s.signal_category = %s)
          AND {agent_decisions.card_sql(fields)}
        ORDER BY s.id
        """, (since, category, category))
    return [{"key": f"flow:{int(row['signal_id'])}", "signal_id": int(row["signal_id"]), "kind": "flow",
             "flow": True, "fields": list(fields), "label": row["label"] or "", "recipe": row["recipe"],
             "accepted": {field: card_field_value(field, row) for field in fields}} for row in found]


def scores(category: str | None, since: datetime) -> list[dict[str, Any]]:
    """Кандидаты баллов: ступени, которые второй вызов «Карточки» поставил с since (баллы не ждут пересчёта)."""
    found = connection.select_rows(
        """
        SELECT s.id AS signal_id, COALESCE(s.title_ru, s.title) AS label, s.score_band, s.score_profile,
               s.scores_recipe AS recipe
        FROM signals s
        WHERE s.scores_recipe->>'filled_at' IS NOT NULL AND (s.scores_recipe->>'filled_at')::timestamptz >= %s
          AND s.score_band IS NOT NULL AND s.scores_stale_since IS NULL AND s.merged_into_signal_id IS NULL
          AND (%s::text IS NULL OR s.signal_category = %s)
        ORDER BY s.id
        """, (since, category, category))
    return [{"key": f"flow:{int(row['signal_id'])}", "signal_id": int(row["signal_id"]), "kind": "flow",
             "flow": True, "label": row["label"] or "", "accepted": row["score_band"], "recipe": row["recipe"],
             "profile": row["score_profile"]} for row in found]


def summary(fields: list[str], category: str | None, limit: int) -> list[dict[str, Any]]:
    """Последние тексты «Сути и перевода»: суть и русский заголовок принятых «Отбором» карточек, новые сверху (у
    сигнала ленты они из обработки его статьи). Правка человека лежит отдельной записью поверх, в сигнале текст
    модели. Строк не больше limit: числа у «Сути» нет, только «было / стало»."""
    columns = {"summary": "summary", "title": "title_ru"}
    found = connection.select_rows(
        """
        SELECT s.id AS signal_id, COALESCE(s.title_ru, s.title) AS label, s.summary, s.title_ru
        FROM signals s
        WHERE s.otbor_decision = %s AND s.merged_into_signal_id IS NULL
          AND (btrim(COALESCE(s.summary, '')) <> '' OR btrim(COALESCE(s.title_ru, '')) <> '')
          AND (%s::text IS NULL OR s.signal_category = %s)
        ORDER BY COALESCE(s.accepted_at, s.first_seen_at) DESC NULLS LAST, s.id DESC
        LIMIT %s
        """, (ACCEPT, category, category, int(limit)))
    rows: list[dict[str, Any]] = []
    for row in found:
        for field in fields:
            text = " ".join(str(row[columns[field]] or "").split())
            if text and len(rows) < limit:
                rows.append({"key": f"flow:{int(row['signal_id'])}:{field}", "signal_id": int(row["signal_id"]),
                             "kind": "text", "field": field, "flow": True, "label": row["label"] or "",
                             "accepted": text})
    return rows


def dedup(since: datetime, version: int, limit: int) -> list[dict[str, Any]]:
    """Пары последних прогонов судьи перепечаток с since, решённые при действующей версии набора «Дедупа» (судья
    радара решённые пары не хранит): статьи пары, их сигналы ленты и ответ судьи «одно ли событие». Прогон «с» тоже
    за судьёй перепечаток (тот же вход и модель), поэтому сдвиг меряет правила, а не разницу судей. Новые прогоны
    первыми."""
    jobs = connection.select_rows(
        """
        SELECT j.result_json->'verdicts' AS verdicts FROM background_jobs j
        WHERE j.kind = 'reprint_review' AND j.status = 'ok' AND j.finished_at >= %s
          AND jsonb_typeof(j.result_json->'verdicts') = 'array'
          AND EXISTS (SELECT 1 FROM ai_processing_runs r WHERE r.job_id = j.id AND r.stage = 'reprint_review'
                      AND COALESCE(NULLIF(r.recipe->>'expert_rules_version', '')::int, 0) = %s)
        ORDER BY j.finished_at DESC, j.id DESC
        """, (since, int(version)))
    judged = [(int(one["a_id"]), int(one["b_id"]), one.get("same_event") is True) for job in jobs
              for one in job["verdicts"] or [] if isinstance(one, dict) and not one.get("error")
              and str(one.get("a_id") or "").isdigit() and str(one.get("b_id") or "").isdigit()]
    articles = sorted({one for a, b, _same in judged for one in (a, b)})
    signals = {int(row["origin_article_id"]): row for row in connection.select_rows(
        "SELECT id, origin_article_id, COALESCE(title_ru, title) AS label FROM signals"
        " WHERE origin = 'feed' AND origin_article_id = ANY(%s)", (articles,))}
    rows: list[dict[str, Any]] = []
    seen: set[tuple[int, int]] = set()
    for a, b, same in judged:
        if a not in signals or b not in signals or len(rows) >= limit:
            continue
        pair = [int(signals[a]["id"]), int(signals[b]["id"])]
        if pair[0] == pair[1] or tuple(sorted(pair)) in seen:
            continue
        seen.add(tuple(sorted(pair)))
        rows.append({"key": f"flow:pair:{pair[0]}:{pair[1]}", "signal_id": pair[0], "pair": pair, "kind": "pair",
                     "flow": True, "articles": [a, b], "judge": "reprint", "accepted": same,
                     "label": signals[a]["label"] or ""})
    return rows

"""Сторож решений агента: раз в сутки, только код. Через 14 дней после новой версии набора правил сравнивает доли
решений агента за эти 14 дней и за 14 дней до неё; доля изменилась больше чем в 1,5 раза, и случайностью это не
объяснить: предупреждение в «Ждут решения» с версиями, долями до и после, «Оставить правила» и «Откатить» (с
подтверждением). Согласование посреди счёта его не обнуляет; меньше 20 решений в любом окне: сторож молчит."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import agent_watch, api, cli, config
from oiltech_digest.db import agent_watch_store, connection, feedback_store, repository
from oiltech_digest.feed_window import MSK
from oiltech_digest.feedback_journal_base import JournalRefused
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.expert_rules_support import agent_rules, alarm, approve, approved, checked, proposal
from tests.os_journal_support import outcomes, settings, waiting

RULE = "Рядовой контракт на сервис без новизны: не брать."
# Утро, когда у версии, выпущенной сегодня, уже есть полные 14 дней.
COMPARED = 15


def _morning(days: int = 0) -> datetime:
    """09:00 по Москве через days дней: сторож смотрит раз в сутки с утра."""
    today = datetime.now(MSK).replace(hour=9, minute=0, second=0, microsecond=0)
    return today + timedelta(days=days)


def _decisions(count: int, *, decision: str, category: str | None, version: int, days_ago: float) -> None:
    """Решения «Отбора» одной задачи: решение, категория, версия набора правил и когда задача их записала."""
    with connection.get_connection() as conn:
        job = conn.execute("INSERT INTO background_jobs (kind, status, finished_at)"
                           " VALUES ('otbor', 'ok', now() - %s * interval '1 day') RETURNING id",
                           (days_ago,)).fetchone()[0]
        conn.execute(
            "INSERT INTO signals (signal_key, title, theme, origin, otbor_decision, signal_category, otbor_recipe)"
            " SELECT 'watch-' || %s || '-' || n, 'Решение ' || n, 'Бурение', 'radar', %s, %s,"
            "        jsonb_build_object('job_id', %s::bigint, 'expert_rules_version', %s::int)"
            " FROM generate_series(1, %s) n", (job, decision, category, job, version, count))
        conn.commit()


def _alarms(person) -> list[dict]:
    """Предупреждения сторожа, которые ждут решения."""
    return [one for one in waiting(person)["decisions"] if one["kind"] == "alarm" and one["outcome"] is None]


def _waiting(person) -> int:
    """Число решений, которые ждут администратора."""
    return waiting(person)["counts"]["waiting"]


def _alarm_row(alarm_id: int) -> tuple[str, str | None]:
    """Статус тревоги в журнале и почему устарела."""
    [row] = connection.select_rows("SELECT status, details->>'stale_reason' AS why FROM feedback_actions WHERE id = %(id)s",
                                   {"id": alarm_id})
    return row["status"], row["why"]


def test_a_shift_of_the_otbor_share_after_a_new_rule_version_raises_one_alarm_with_a_rollback(issue):
    admin, colleague = issue["admin"], issue["colleague"]
    version = approved("otbor", "decision", RULE)
    # 14 дней до версии: технологий принято 25 из 100 (25%); 14 дней на ней: 5 из 100 (5%). Бизнес без изменений.
    _decisions(25, decision="accept", category="technology", version=0, days_ago=3)
    _decisions(25, decision="accept", category="business", version=0, days_ago=3)
    _decisions(50, decision="reject", category=None, version=0, days_ago=3)
    _decisions(5, decision="accept", category="technology", version=version, days_ago=-2)
    _decisions(25, decision="accept", category="business", version=version, days_ago=-2)
    _decisions(70, decision="reject", category=None, version=version, days_ago=-2)
    # Решения позже 14 дней в сравнение не идут.
    _decisions(60, decision="accept", category="technology", version=version, days_ago=-14.5)

    # Первые дни на версии: решения уже разошлись, но окно неполное, и сторож ждёт.
    due = (datetime.now(MSK) + timedelta(days=14)).strftime("%d.%m.%Y")
    seen = agent_watch.scheduler_step(_morning(3))
    assert seen["agents"]["otbor"]["quiet"] == f"от версии {version} не прошло 14 дней, сравнение после {due}"
    assert _alarms(admin) == []

    agent_watch.scheduler_step(_morning(COMPARED))

    [alarm] = _alarms(admin)
    assert (alarm["agent"], alarm["version"]) == ("otbor", version)
    assert [(one["label"], one["before"], one["after"]) for one in alarm["shifts"]] == [
        ("принято «технология»", 25.0, 5.0)]
    assert (alarm["windows"]["before"], alarm["windows"]["after"], alarm["windows"]["days"]) == (100, 100, 14)
    assert alarm["can_decide"] is True and alarm["rollback"]["to_version"] == 0
    assert _waiting(admin) == 1

    # Тот же день: сторож уже смотрел; потом версию он больше не сравнивает.
    agent_watch.scheduler_step(_morning(COMPARED))
    seen = agent_watch.scheduler_step(_morning(COMPARED + 1))
    assert seen["agents"]["otbor"] == {"version": version, "quiet": "новых версий после последнего сравнения нет"}
    assert len(_alarms(admin)) == 1

    # Откат опасен (правила версии перестанут действовать): только администратору и только с подтверждением.
    path = f"/api/feedback-journal/alarms/{alarm['id']}/rollback"
    assert colleague.post(path, json={"confirm": True}).status_code == 403
    assert admin.post(path, json={"confirm": False}).status_code == 409
    done = admin.post(path, json={"confirm": True})
    assert done.status_code == 200, done.text
    assert (done.json()["from_version"], done.json()["to_version"]) == (version, 0)
    assert agent_rules("otbor")["version"] == 0
    assert outcomes(admin)[alarm["key"]] == "rollback" and _waiting(admin) == 0


def test_a_difference_that_chance_explains_is_not_an_alarm(issue):
    """24.12 на проде: в первую ночь после новых правил бизнеса принято 11 из 37 против 18% до них, к обеду сдвига не
    стало. Доля выросла больше чем в полтора раза, но на таких числах это бывает и само."""
    version = approved("otbor", "decision", RULE)
    _decisions(37, decision="accept", category="business", version=0, days_ago=3)
    _decisions(163, decision="reject", category=None, version=0, days_ago=3)
    _decisions(11, decision="accept", category="business", version=version, days_ago=-1)
    _decisions(26, decision="reject", category=None, version=version, days_ago=-1)

    seen = agent_watch.scheduler_step(_morning(COMPARED))

    assert (seen["agents"]["otbor"]["before"], seen["agents"]["otbor"]["after"]) == (200, 37)
    assert seen["agents"]["otbor"]["shifts"] == [] and _alarms(issue["admin"]) == []


def test_the_chance_limit_is_shared_by_all_shares_of_the_agent(issue):
    """Одна доля из трёх: случайно такая разница бывает реже, чем раз в сто, но у трёх долей порог делится на три."""
    version = approved("otbor", "decision", RULE)
    _decisions(10, decision="accept", category="business", version=0, days_ago=3)
    _decisions(190, decision="reject", category=None, version=0, days_ago=3)
    _decisions(26, decision="accept", category="business", version=version, days_ago=-1)
    _decisions(174, decision="reject", category=None, version=version, days_ago=-1)
    share = agent_watch.Share
    assert agent_watch.CHANCE / 3 < agent_watch.chance(
        "otbor", share("бизнес", 5.0, 10, 200), share("бизнес", 13.0, 26, 200)) < agent_watch.CHANCE

    seen = agent_watch.scheduler_step(_morning(COMPARED))

    assert seen["agents"]["otbor"]["shifts"] == [] and _alarms(issue["admin"]) == []


def _released(agent: str, version: int, *, in_days: float) -> None:
    """Версию набора согласовали через in_days дней от сегодня."""
    with connection.get_connection() as conn:
        conn.execute("UPDATE expert_rule_sets SET created_at = now() + %s * interval '1 day'"
                     " WHERE agent = %s AND version = %s", (in_days, agent, version))
        conn.commit()


def test_a_rule_approved_midway_does_not_restart_the_count(issue):
    """Списки правил выходят раз в неделю. Сдвиг дала первая версия, вторую согласовали через пять дней: сторож всё
    равно сравнивает 14 дней от первой, называет обе, и откат снимает обе."""
    admin = issue["admin"]
    first = approved("otbor", "decision", RULE)
    second = approved("otbor", "decision", "Подборки новостей не брать.")
    _released("otbor", second, in_days=5)
    _decisions(25, decision="accept", category="technology", version=0, days_ago=3)
    _decisions(75, decision="reject", category=None, version=0, days_ago=3)
    _decisions(2, decision="accept", category="technology", version=first, days_ago=-2)
    _decisions(48, decision="reject", category=None, version=first, days_ago=-2)
    _decisions(3, decision="accept", category="technology", version=second, days_ago=-9)
    _decisions(47, decision="reject", category=None, version=second, days_ago=-9)

    agent_watch.scheduler_step(_morning(COMPARED))

    [alarm] = _alarms(admin)
    assert (alarm["version"], alarm["windows"]["before"], alarm["windows"]["after"]) == (second, 100, 100)
    assert alarm["since_version"] == first
    assert (alarm["rollback"]["versions"], alarm["rollback"]["to_version"]) == ([second, first], 0)

    # Вторая версия уже внутри сравненного окна. Третья вышла после него: счёт начинается от неё.
    seen = agent_watch.scheduler_step(_morning(COMPARED + 1))
    assert seen["agents"]["otbor"]["quiet"] == "новых версий после последнего сравнения нет"
    done = admin.post(f"/api/feedback-journal/alarms/{alarm['id']}/rollback", json={"confirm": True})
    assert done.status_code == 200, done.text
    assert (done.json()["from_version"], done.json()["to_version"]) == (second, 0)
    third = approved("otbor", "decision", "Поздравления не брать.")
    _released("otbor", third, in_days=16.5)
    seen = agent_watch.scheduler_step(_morning(COMPARED + 3))
    assert seen["agents"]["otbor"]["since"] == third


def test_an_old_version_returned_by_a_rollback_is_not_compared(issue):
    """Откатили к версии, которая вышла давно: её первые дни прошли, сравнивать обрывок того времени незачем."""
    old = approved("otbor", "decision", RULE)
    _released("otbor", old, in_days=-40)
    seen = agent_watch.scheduler_step(_morning())
    assert seen["agents"]["otbor"] == {"version": old, "quiet": "новых версий после последнего сравнения нет"}


def test_the_full_comparison_replaces_an_alarm_of_the_first_night(issue):
    """Тревогу поднял прежний сторож по первой ночи. Полные 14 дней сдвига не показали: она устарела."""
    admin = issue["admin"]
    version = approved("otbor", "decision", RULE)
    set_id = connection.select_rows("SELECT id FROM expert_rule_sets WHERE agent = 'otbor' AND current", {})[0]["id"]
    early = feedback_store.create_action(
        "watch_alarm", "pending", agents=["otbor"], author="Сторож решений",
        details={"agent": "otbor", "set_id": set_id, "version": version, "days": 14, "windows": {
            "before": 100, "after": 37}, "shifts": [{
                "key": "business", "label": "принято «бизнес»", "before": 18.4, "after": 29.7, "before_count": 18,
                "after_count": 11, "unit": "%"}]})
    _decisions(20, decision="accept", category="business", version=0, days_ago=3)
    _decisions(80, decision="reject", category=None, version=0, days_ago=3)
    _decisions(19, decision="accept", category="business", version=version, days_ago=-2)
    _decisions(81, decision="reject", category=None, version=version, days_ago=-2)
    assert _waiting(admin) == 1

    agent_watch.scheduler_step(_morning(COMPARED))

    status, why = _alarm_row(early)
    assert status == "stale" and "сторож сравнил 14 дней до и после версии" in why
    assert _waiting(admin) == 0


def test_a_failure_of_one_agent_is_retried_and_does_not_stop_the_others(issue, monkeypatch):
    approved("otbor", "decision", RULE)
    approved("card", "theme", "Обзор рынка одной технологии: тема рынка.")
    metrics = dict(agent_watch.METRICS)

    def broken(**window):
        raise RuntimeError("нет связи с базой")

    monkeypatch.setitem(agent_watch.METRICS, "otbor", broken)
    seen = agent_watch.scheduler_step(_morning(COMPARED))
    assert seen["agents"]["otbor"] == {"error": "нет связи с базой"} and "quiet" in seen["agents"]["card"]

    monkeypatch.setitem(agent_watch.METRICS, "otbor", metrics["otbor"])
    seen = agent_watch.scheduler_step(_morning(COMPARED + 1))
    assert seen["agents"]["otbor"]["compared"] is True


def test_chance_counts_a_rare_value_exactly():
    """Редкая тема: 1 из 1000 до версии и 2 из 60 на ней. Доля выросла в 33 раза, но это бывает и само: примерно раз в
    сто. Большой сдвиг на сотнях решений случайностью не объяснить."""
    share = agent_watch.Share
    assert 0.005 < agent_watch.chance("card", share("тема", 0.1, 1, 1000), share("тема", 3.3, 2, 60)) < 0.02
    assert agent_watch.chance("scores", share("сильный", 4.0, 40, 1000), share("сильный", 1.0, 10, 1000)) < 0.001
    # Поиск: находок на тему за прогон, а не доля.
    assert agent_watch.chance("search", share("находок", 3.0, 156, 52), share("находок", 2.9, 151, 52)) > 0.5
    assert agent_watch.chance("search", share("находок", 3.0, 156, 52), share("находок", 1.0, 52, 52)) < 0.001


def test_the_window_before_a_version_is_measured_once_and_does_not_melt_with_the_job_log(issue):
    """Время решений «Отбора» лежит в задачах, а задачи старше срока хранения удаляются. Доли до версии сторож считает
    в первый день на ней: иначе окно тает с каждым днём, и его остаток однажды даёт ложную тревогу."""
    version = approved("otbor", "decision", RULE)
    # До версии технологий принято 10 из 60 (16,7%), на версии 8 из 50 (16%): сдвига нет.
    _decisions(40, decision="reject", category=None, version=0, days_ago=5)
    _decisions(10, decision="accept", category="technology", version=0, days_ago=2)
    _decisions(10, decision="reject", category=None, version=0, days_ago=2)
    _decisions(8, decision="accept", category="technology", version=version, days_ago=0)
    _decisions(42, decision="reject", category=None, version=version, days_ago=0)
    agent_watch.scheduler_step(_morning())

    # Чистка удалила раннюю задачу окна: от него осталось 20 решений, технологий среди них половина.
    with connection.get_connection() as conn:
        conn.execute("DELETE FROM background_jobs WHERE finished_at < now() - interval '4 days'")
        conn.commit()
    seen = agent_watch.scheduler_step(_morning(COMPARED))

    assert _alarms(issue["admin"]) == []
    assert (seen["agents"]["otbor"]["before"], seen["agents"]["otbor"]["shifts"]) == (60, [])


def test_moved_score_bounds_are_not_a_shift_of_the_agent(issue, monkeypatch):
    """Границы ступеней сменили, когда сторож уже смотрел на версию набора: обе доли считаются по новым границам."""
    version = approved("scores", "criteria", "Контракт на сотни скважин: сильный сигнал.")
    _scored(30, "useful", version=0, days_ago=2)
    _scored(30, "useful", version=version, days_ago=0)
    with connection.get_connection() as conn:
        conn.execute("UPDATE signals SET score = 66 WHERE score_band = 'useful'")
        conn.commit()
    agent_watch.scheduler_step(_morning())

    monkeypatch.setattr(config, "SIGNAL_SCORE_BANDS", (80, 70, 50))
    cli.main(["refresh-score-bands", "--apply"])
    seen = agent_watch.scheduler_step(_morning(COMPARED))

    assert (seen["agents"]["scores"]["before"], seen["agents"]["scores"]["shifts"]) == (30, [])
    assert _alarms(issue["admin"]) == []


def test_rollback_from_an_alarm_takes_back_everything_approved_in_a_row_from_the_same_weekly_list(issue):
    """Сдвиг дал набор целиком: «Откатить» снимает все версии, которые подряд выпустили согласования предложений того
    же недельного списка; в подтверждении все правила, которые перестанут действовать, и те, что вернутся."""
    admin = issue["admin"]
    earlier_text = "Подборки новостей не брать."
    assert approved("otbor", "decision", earlier_text) == 1
    _released("otbor", 1, in_days=-40)
    [earlier] = agent_rules("otbor")["rules"]
    refined_text = "Подборки и дайджесты новостей не брать."
    first = proposal("otbor", "decision", RULE)
    second = proposal("otbor", "decision", refined_text, kind="refine", replaces=(int(earlier["id"]),))
    checked(first, "otbor", also=(second,))
    assert (approve(admin, first)["version"], approve(admin, second)["version"]) == (2, 3)
    _decisions(25, decision="accept", category="technology", version=0, days_ago=3)
    _decisions(75, decision="reject", category=None, version=0, days_ago=3)
    _decisions(3, decision="accept", category="technology", version=3, days_ago=0)
    _decisions(97, decision="reject", category=None, version=3, days_ago=0)

    agent_watch.scheduler_step(_morning(COMPARED))

    [alarm] = _alarms(admin)
    preview = alarm["rollback"]
    assert (alarm["version"], preview["versions"], preview["to_version"]) == (3, [3, 2], 1)
    assert [one["text"] for one in preview["stops"]] == [RULE, refined_text]
    assert [one["text"] for one in preview["returns"]] == [earlier_text]
    done = admin.post(f"/api/feedback-journal/alarms/{alarm['id']}/rollback", json={"confirm": True})
    assert done.status_code == 200, done.text
    assert (done.json()["from_version"], done.json()["to_version"]) == (3, 1)
    assert [rule["text"] for rule in agent_rules("otbor")["rules"]] == [earlier_text]
    # Оба предложения списка отменены; согласованное раньше списка действует.
    assert [outcomes(admin)[f"rule:{one}"] for one in (first, second)] == ["removed", "removed"]


def test_a_rollback_waits_for_the_other_admin_and_refuses_once_the_rules_are_kept(issue):
    """Два администратора на одном предупреждении: один оставил правила, второй в тот же миг откатывает. Действует
    первое решение, второе отказывает, и набор прежний."""
    approved("otbor", "decision", RULE)
    warning = alarm("otbor")

    with connection.get_connection() as first, ThreadPoolExecutor(max_workers=1) as pool:
        feedback_store.get_action(warning, for_update=True, conn=first)
        second = pool.submit(agent_watch.rollback, warning, author="второй администратор", user_id=None)
        with pytest.raises(TimeoutError):
            second.result(timeout=1)
        feedback_store.set_status(warning, feedback_store.DONE, details={"kept": True}, conn=first)
        first.commit()
        with pytest.raises(JournalRefused, match="уже не ждёт решения"):
            second.result(timeout=20)

    assert [rule["text"] for rule in agent_rules("otbor")["rules"]] == [RULE]


def test_an_alarm_whose_version_changed_past_it_leaves_and_the_next_watch_marks_it_stale(issue):
    admin = issue["admin"]
    version = approved("otbor", "decision", RULE)
    _decisions(25, decision="accept", category="technology", version=0, days_ago=3)
    _decisions(75, decision="reject", category=None, version=0, days_ago=3)
    _decisions(3, decision="accept", category="technology", version=version, days_ago=0)
    _decisions(97, decision="reject", category=None, version=version, days_ago=0)
    agent_watch.scheduler_step(_morning(COMPARED))
    [alarm] = _alarms(admin)

    # Новое согласование выпустило следующую версию: откатывать из тревоги уже нечего.
    approved("otbor", "decision", "Подборки новостей не брать.")
    # Тревога по прежней версии ни о чём: ждать решения ей нечего.
    assert _alarms(admin) == [] and _waiting(admin) == 0
    agent_watch.scheduler_step(_morning(COMPARED + 1))
    assert _alarm_row(alarm["id"]) == ("stale", f"версия {version} набора больше не действует")


def _scored(count: int, band: str, *, version: int, days_ago: float, theme: str = "Бурение",
            event_type: str = "contract") -> None:
    """Карточки с баллами: ступень, тема и тип события, версия набора у «Карточки» и баллов, когда заполнены."""
    with connection.get_connection() as conn:
        conn.execute(
            "INSERT INTO signals (signal_key, title, theme, event_type, score_band, card_recipe, scores_recipe)"
            " SELECT 'scored-' || md5(random()::text) || n, 'Карточка ' || n, %(theme)s, %(type)s, %(band)s, r, r"
            " FROM generate_series(1, %(count)s) n, LATERAL (SELECT jsonb_build_object('expert_rules_version',"
            "      %(version)s::int, 'filled_at', to_char(now() - %(days)s * interval '1 day',"
            "      'YYYY-MM-DD\"T\"HH24:MI:SS.USOF')) AS r) recipe",
            {"theme": theme, "type": event_type, "band": band, "count": count, "version": version,
             "days": days_ago})
        conn.commit()


def _run(kind: str, result: dict, *, stage: str, version: int, days_ago: float) -> None:
    """Прогон судьи «Дедупа» или поиска радара: итог задачи и запись расхода с версией набора."""
    from psycopg.types.json import Json

    with connection.get_connection() as conn:
        job = conn.execute("INSERT INTO background_jobs (kind, status, result_json, finished_at)"
                           " VALUES (%s, 'ok', %s, now() - %s * interval '1 day') RETURNING id",
                           (kind, Json(result), days_ago)).fetchone()[0]
        conn.execute("INSERT INTO ai_processing_runs (job_id, stage, provider, cost_usd, status, recipe)"
                     " VALUES (%s, %s, 'openai', 0.01, 'ok', %s)",
                     (job, stage, Json({"expert_rules_version": version})))
        conn.commit()


def _radar(*, findings: int, topics: int, status: str = "ok") -> dict:
    """Итог прогона радара в задаче: столько находок на каждую тему."""
    return {"signal_discovery": True, "applied": {"topics": [
        {"topic": f"Тема {n}", "web_status": status, "signal_ids": list(range(findings))} for n in range(topics)]}}


def test_scores_card_dedup_and_search_shifts_raise_their_alarms(issue):
    admin = issue["admin"]
    versions = {agent: approved(agent, step, text, topic=topic) for agent, step, text, topic in (
        ("scores", "criteria", "Контракт на сотни скважин: сильный сигнал.", None),
        ("card", "theme", "Обзор рынка одной технологии: тема рынка.", None),
        ("dedup", "same_event", "Пересказы одного контракта: одно событие.", None),
        ("search", "topics", "бурение на обсадной колонне", "Бурение"))}
    # Баллы и «Карточка»: до версии полезные, бурение, контракты; на версии сильные, рынок, обзоры.
    _scored(30, "useful", version=0, days_ago=2)
    _scored(30, "strong", version=versions["scores"], days_ago=0, theme="Рынок", event_type="market_review")
    with connection.get_connection() as conn:
        conn.execute("UPDATE signals SET card_recipe = jsonb_set(card_recipe, '{expert_rules_version}', %s)"
                     " WHERE theme = 'Рынок'", (str(versions["card"]),))
        conn.commit()
    # «Дедуп»: до версии «одно событие» у 2 пар из 20, на версии у 12 из 20 (судья перепечаток).
    pairs = lambda same: [{"a_id": n, "b_id": n + 100, "same_event": n < same} for n in range(20)]  # noqa: E731
    _run("reprint_review", {"verdicts": pairs(2)}, stage="reprint_review", version=0, days_ago=2)
    _run("reprint_review", {"verdicts": pairs(12)}, stage="reprint_review", version=versions["dedup"], days_ago=0)
    # Поиск: до версии 10 новых находок на тему за прогон, на версии 4.
    _run("signal_discovery", _radar(findings=10, topics=20), stage="radar_research", version=0, days_ago=2)
    _run("signal_discovery", _radar(findings=4, topics=20), stage="radar_research", version=versions["search"],
         days_ago=0)

    seen = agent_watch.scheduler_step(_morning(COMPARED))

    alarms = {row["agent"]: row for row in _alarms(admin)}
    assert sorted(alarms) == ["card", "dedup", "scores", "search"], seen
    assert {(one["label"], one["before"], one["after"]) for one in alarms["scores"]["shifts"]} == {
        ("ступень «полезный»", 100.0, 0.0), ("ступень «сильный»", 0.0, 100.0)}
    assert {one["label"] for one in alarms["card"]["shifts"]} == {
        "тема «Бурение»", "тема «Рынок»", "тип события «contract»", "тип события «market_review»"}
    assert [(one["before"], one["after"]) for one in alarms["dedup"]["shifts"]] == [(10.0, 60.0)]
    assert [(one["label"], one["before"], one["after"]) for one in alarms["search"]["shifts"]] == [
        ("новых находок на тему за прогон", 10.0, 4.0)]


def test_the_watch_reads_the_radar_run_as_the_core_stores_it(issue, monkeypatch):
    """Ответ воркера проходит настоящий приём ядра. Сменится форма итога, и упадёт этот тест, а не замолчит сторож."""
    monkeypatch.setattr(config, "EXTERNAL_WORKER_TOKEN_HASH", api._sha256_hex("worker-token"))

    def topic(name: str, status: str, found: int) -> dict:
        findings = [{"title": f"{name}: находка {n}", "theme": name, "summary": "", "companies": [], "score": 0,
                     "maturity": "watch", "signal_key": f"{name}-{n}", "evidence_count": 1, "evidence": [
                         {"source_url": f"https://new.example/{name}/{n}", "title": f"{name}: находка {n}"}]}
                    for n in range(found)]
        return {"topic": name, "web_search": {"status": status, "research": {}},
                "candidates": [{"signal": one} for one in findings]}

    run = {"topics": [topic("Бурение", "ok", 3), topic("Добыча", "empty", 0), topic("Химия", "error", 0)],
           "dedup": {"judged": 150, "same": 18}}
    for payload in ({}, {"dry_run": True}):
        repository.create_background_job("signal_discovery", payload, queue_name="external-agents",
                                         execution_region="external")
        job = repository.claim_external_background_job(
            queue_names=["external-agents"], capabilities=[], worker_id="nl",
            lease_token_hash=api._sha256_hex("lease"), lease_seconds=600)
        done = TestClient(api.app).post(
            f"/api/external-worker/jobs/{job['id']}/complete", headers={"Authorization": "Bearer worker-token"},
            json={"lease_token": "lease", "result": {"signal_discovery": True, "run": run, "config": {
                "offline": False, "dry_run": bool(payload)}}})
        assert done.status_code == 200, done.text

    now = datetime.now(timezone.utc)
    window = {"since": now - timedelta(days=1), "until": now + timedelta(days=1)}
    # Находок три на две темы: на третью поиск не ответил. Сухой прогон не в счёт.
    assert agent_watch_store.search(**window) == (3, 2)
    assert agent_watch_store.dedup(**window) == {"same": 18, "different": 132}


def test_a_search_that_almost_stopped_finding_raises_an_alarm(issue):
    """Находок после новых подсказок меньше двадцати: порог сторожа считает прогоны тем, а не находки."""
    version = approved("search", "topics", "бурение на обсадной колонне", topic="Бурение")
    _run("signal_discovery", _radar(findings=3, topics=52), stage="radar_research", version=0, days_ago=2)
    _run("signal_discovery", _radar(findings=0, topics=40), stage="radar_research", version=version, days_ago=-2)

    seen = agent_watch.scheduler_step(_morning(COMPARED))

    [alarm] = _alarms(issue["admin"])
    assert [(one["before"], one["after"]) for one in alarm["shifts"]] == [(3.0, 0.0)], seen


def test_dedup_counts_a_reprint_pair_judged_many_times_once(issue):
    """Сверка раз в 2 часа судит «разные» пары снова: доля «одно событие» не должна зависеть от частоты сверки."""
    different = [{"a_id": n, "b_id": n + 100, "same_event": False} for n in range(4)]
    for _ in range(6):
        _run("reprint_review", {"verdicts": different}, stage="reprint_review", version=0, days_ago=1)
    _run("reprint_review", {"verdicts": [{"a_id": 107, "b_id": 7, "same_event": True}]}, stage="reprint_review",
         version=0, days_ago=1)

    now = datetime.now(timezone.utc)
    assert agent_watch_store.dedup(since=now - timedelta(days=3), until=now + timedelta(days=1)) == {
        "same": 1, "different": 4}


def test_card_fields_set_by_people_are_not_the_agent_decisions(issue):
    admin = issue["admin"]
    version = approved("card", "theme", "Обзор рынка одной технологии: тема рынка.")
    _scored(30, "useful", version=0, days_ago=2)
    _scored(25, "useful", version=version, days_ago=0)
    # Ещё 25 карточкам версии тему и тип события поставил администратор («Атрибуты сигнала»): решения людей.
    _scored(25, "useful", version=version, days_ago=0, theme="Рынок", event_type="market_review")
    with connection.get_connection() as conn:
        conn.execute("UPDATE signals SET card_set_by = jsonb_build_object('theme', 'human', 'event_type', 'human')"
                     " WHERE theme = 'Рынок'")
        conn.commit()

    seen = agent_watch.scheduler_step(_morning(COMPARED))

    # Решения агента на версии: 25 карточек, «Бурение» и контракты, как до версии: сдвига нет.
    assert [row for row in _alarms(admin) if row["agent"] == "card"] == [], seen
    assert seen["agents"]["card"]["after"] == 25


def test_the_watch_is_silent_with_fewer_than_twenty_decisions_in_a_window(issue):
    admin = issue["admin"]
    version = approved("otbor", "decision", RULE)
    _decisions(10, decision="accept", category="technology", version=0, days_ago=3)
    _decisions(30, decision="reject", category=None, version=0, days_ago=3)
    # На версии за 14 дней 15 решений: технологий 1 из 15, но решений мало для вывода.
    _decisions(1, decision="accept", category="technology", version=version, days_ago=0)
    _decisions(14, decision="reject", category=None, version=version, days_ago=0)

    seen = agent_watch.scheduler_step(_morning(COMPARED))

    assert _alarms(admin) == []
    assert seen["agents"]["otbor"]["quiet"] == f"решений за 14 дней после версии {version}: 15, нужно не меньше 20"


def test_a_new_number_of_days_works_from_the_next_version(issue):
    """Окно до версии посчитано один раз, и число решений в нём сторож подписывает теми днями, за которые считал."""
    approved("otbor", "decision", RULE)
    _decisions(15, decision="reject", category=None, version=0, days_ago=3)
    agent_watch.scheduler_step(_morning())
    settings(issue["admin"], watch_days=21)

    seen = agent_watch.scheduler_step(_morning(COMPARED))

    assert seen["agents"]["otbor"]["quiet"].startswith("решений за 14 дней до версии")

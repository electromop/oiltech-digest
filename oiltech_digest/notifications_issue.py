"""Уведомления о выпуске: «Скоро закроется выпуск» и «Вышел выпуск».

Прошлый месяц закрывается в ночь на FEED_ROLLOVER_DAY. Напоминание приходит 1-го числа и ещё раз за три дня до закрытия тем,
чьи отметки «в дайджест» вошли в два последних закрытых выпуска, а если отметок там нет ничьих, всем администраторам. Дело
сделано, когда человек с 1-го числа отметил карточку этого месяца: напоминание у него гаснет, повтор не приходит. После
закрытия место напоминания занимает «Вышел выпуск»: его в 8:00 получают все допущенные учётки, если в выпуске есть хотя бы
один материал.

Сколько сильных и полезных карточек в лентах, считает шаг: при чтении это долго. Отметки читаются сразу, поэтому
напоминание гаснет без шага, а число «пришло после последней отметки» показывается, только пока та отметка и правда
последняя."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from oiltech_digest import feed_window
from oiltech_digest.db import marks, repository
from oiltech_digest.db import notifications_store as store
from oiltech_digest.feed_window import MSK
from oiltech_digest.notifications_base import (CATCH_UP, CLOSE, DUE, ISSUE, PAST, Action, Event, Planned, Shown, day,
                                               month_name)
from oiltech_digest.processing import digest_materials
from oiltech_digest.processing.digest_materials import plural

REMINDER_TIME, RELEASE_TIME = time(9), time(8)
REPEAT_DAYS = 3


def _month_before(moment: date) -> str:
    return feed_window.month_key((moment.replace(day=1) - timedelta(days=1)).replace(day=1))


def _closes(month: str) -> datetime:
    return datetime.combine(feed_window.last_open_day(month) + timedelta(days=1), time(), MSK)


# --- Скоро закроется выпуск ----------------------------------------------------------------------


def _reminders_from(month: str) -> datetime:
    """1-е число следующего месяца: с этого дня отметка карточки месяца значит, что дело сделано."""
    return _closes(month).replace(day=1)


def planned_closing(_conn, now: datetime) -> list[Planned]:
    month = _month_before(now.astimezone(MSK).date())
    first, closes = _reminders_from(month).date(), _closes(month)
    days = [one for one in (first, closes.date() - timedelta(days=REPEAT_DAYS)) if one >= first]
    return [Planned(f"{CLOSE}:{month}:{one}", datetime.combine(one, REMINDER_TIME, MSK), closes, month)
            for one in sorted(set(days))]


def build_closing(conn, planned: Planned, _since: datetime) -> Event:
    month, first = planned.month, _reminders_from(planned.month)
    people = _who_marks(conn, month)
    if planned.at.date() > first.date():
        done = {by for by, at in _marks_of(conn, month) if at >= first}
        people = [one for one in people if one not in done]
    return Event(CLOSE, planned.key, planned.at, people, due_at=planned.until, data={"month": month})


def _who_marks(conn, month: str) -> list[int]:
    """Чьи отметки вошли в два закрытых выпуска перед этим; нет таких: все администраторы."""
    last = _month_before(feed_window.parse_month(month))
    closed = (last, _month_before(feed_window.parse_month(last)))
    authors = {by for one in closed for by, _at in _marks_on(conn, repository.issue_composition(one, conn=conn))}
    return sorted(authors & set(store.admitted(conn))) or store.admitted(conn, admins=True)


def _marks_on(conn, found: dict[str, list[int]]) -> list[tuple[int | None, datetime]]:
    """Кто и когда отметил «в дайджест» материалы состава."""
    return conn.execute("SELECT set_by_user_id, updated_at FROM article_marks WHERE article_id = ANY(%s)"
                        " UNION ALL SELECT set_by_user_id, updated_at FROM signal_marks WHERE signal_id = ANY(%s)",
                        (found["article_ids"], found["signal_ids"])).fetchall()


def _marks_of(conn, month: str) -> list[tuple[int | None, datetime]]:
    """Отметки открытого месяца: все карточки, которые попали бы в выпуск, и те, которых в его черновике ещё нет."""
    return _marks_on(conn, repository.issue_composition_by_rule(
        conn, month, article_selected_sql=marks.article_marked_sql("a.id", marks.DIGEST_STATUS),
        signal_selected_sql=marks.signal_marked_sql("sig.id", marks.DIGEST_STATUS), draft_article_ids=()))


def refresh_closing(conn, now: datetime) -> None:
    """Числа горящих напоминаний: сильные и полезные карточки обеих лент за месяц, сколько их пришло после последней
    отметки и сколько материалов вошло в прошлый выпуск."""
    for (month,) in conn.execute("SELECT DISTINCT data->>'month' FROM notifications WHERE kind = %s",
                                 (CLOSE,)).fetchall():
        if now >= _closes(month):
            continue
        last = max((at for _by, at in _marks_of(conn, month)), default=None)
        visible = " OR ".join(f"({repository.showcase_visible_sql(one)})" for one in repository.SIGNAL_SHOWCASES)
        total, later = conn.execute(
            f"""
            SELECT count(*), count(*) FILTER (WHERE s.first_seen_at > %s) FROM signals s
            WHERE ({visible}) AND {repository.signal_issue_month_sql('s')} = %s AND s.score_band IN ('strong', 'useful')
            """, (last, month)).fetchone()
        previous = repository.issue_composition(_month_before(feed_window.parse_month(month)), conn=conn)
        store.update_data(conn, CLOSE, month, {
            "total": total, "later": later, "last": last.isoformat() if last else None,
            "previous": len(previous["article_ids"]) + len(previous["signal_ids"])})


def show_closing(conn, row: dict[str, Any], user_id: int, now: datetime) -> Shown | None:
    data, month = row["data"], row["data"]["month"]
    # По месяцу, а не по сроку из строки: день закрытия могли сменить после напоминания.
    closes = _closes(month)
    if now >= closes:
        return None
    marked, until = _marks_of(conn, month), day(feed_window.last_open_day(month))
    title = f"Выпуск за {month_name(month)} закрывается {until}"
    action = Action("Открыть ленту", f"?screen=signal-radar&month={month}")
    n = len(marked)
    cards = f"{plural(n, 'Отмечена', 'Отмечены', 'Отмечено')} {n} {plural(n, 'карточка', 'карточки', 'карточек')}"
    if any(by == user_id and at >= _reminders_from(month) for by, at in marked):
        return Shown(title, f"{cards}. Отмечать можно до {until}.", action, PAST)
    if not marked:
        text = f"{cards}. Сильных и полезных в лентах {data['total']}, в прошлый выпуск вошло {data['previous']}."
    else:
        last = max(at for _by, at in marked)
        text = f"{cards}, последняя {day(last.astimezone(MSK).date())}."
        counted = datetime.fromisoformat(data["last"]) if data["last"] else None
        later = int(data["later"]) if counted == last else 0
        if later:
            text += (f" После неё {plural(later, 'пришла', 'пришли', 'пришло')} ещё {later}"
                     f" {plural(later, 'сильная или полезная', 'сильные и полезные', 'сильных и полезных')}.")
    return Shown(title, text, action, DUE, deadline=closes)


# --- Вышел выпуск --------------------------------------------------------------------------------


def planned_release(_conn, now: datetime) -> list[Planned]:
    """Последний закрытый месяц, тот, что перед первым открытым; выпуск вышел утром в день закрытия."""
    month = _month_before(feed_window.current(now=now).start)
    at = datetime.combine(_closes(month).date(), RELEASE_TIME, MSK)
    return [Planned(f"{ISSUE}:{month}", at, at + CATCH_UP, month)]


def build_release(conn, planned: Planned, _since: datetime) -> Event | None:
    """Числа из того же состава, что печатает выгрузка; пустой выпуск уведомления не даёт."""
    found = repository.issue_composition(planned.month, conn=conn)
    by_article, by_signal = repository.issue_material_fields(found["article_ids"], found["signal_ids"])
    fields = [*(by_article.get(one) for one in found["article_ids"]), *(by_signal.get(one) for one in found["signal_ids"])]
    if not fields:
        return None
    sections = [digest_materials.section_of((one or {}).get("signal_category")) for one in fields]
    return Event(ISSUE, planned.key, planned.at, store.admitted(conn), data={
        "month": planned.month, "technology": sections.count(digest_materials.TECHNOLOGY),
        "business": sections.count(digest_materials.BUSINESS)})


def show_release(_conn, row: dict[str, Any], _user_id: int, _now: datetime) -> Shown:
    data = row["data"]
    technology, business = int(data["technology"]), int(data["business"])
    total = technology + business
    what = f"В нём {total} {plural(total, 'материал', 'материала', 'материалов')}"
    text = (f"{what}, {technology} о технологиях и {business} о бизнесе." if technology and business
            else f"{what} о {'технологиях' if technology else 'бизнесе'}.")
    return Shown(f"Вышел выпуск за {month_name(data['month'])}", text,
                 Action("Открыть выпуск", f"?screen=digest&month={data['month']}"))

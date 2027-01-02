"""Напоминание администраторам «Предложения правил скоро устареют».

Раз в неделю приходит новый список предложений правил агентам (feedback_slice), и нерешённое из прежнего устаревает.
Напоминание приходит за четыре дня до этого тем, кто решал правила за последние восемь недель, а если их не решал никто,
всем администраторам. Считаются предложения, которые можно согласовать сразу или после разметки расхождений, по тому же
допуску, что на экране «Обратная связь», и правки участников; одни правки напоминания не дают, у них свой срок.

Срок берётся по факту: пока новый список не записан, решить ещё можно, и напоминание горит с тем же сроком, что на
экране. Решать нечего: оно гаснет у всех. После нового списка строка неделю говорит, сколько предложений устарело."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

from oiltech_digest import feedback_settings, feedback_slice, rule_check_verdict
from oiltech_digest.db import feedback_store, rule_check_store
from oiltech_digest.db import notifications_store as store
from oiltech_digest.db.feedback_store import DECISION, PARTICIPANT_EDIT, PENDING, RULE_PROPOSAL
from oiltech_digest.feed_window import MSK
from oiltech_digest.notifications_base import DECIDE, DUE, PAST, Action, Event, Planned, Shown, day
from oiltech_digest.processing.digest_materials import plural

REMINDER_TIME, DAYS_BEFORE = time(10), timedelta(days=4)
DECIDED_LATELY = timedelta(weeks=8)
# Столько строка ещё говорит, чем кончилось.
AFTER = timedelta(days=7)
_ON = ("В понедельник", "Во вторник", "В среду", "В четверг", "В пятницу", "В субботу", "В воскресенье")


def planned(conn, now: datetime) -> list[Planned]:
    """Напоминание о ближайшем срезе по расписанию контура обратной связи."""
    settings = feedback_settings.current(conn=conn)
    local = now.astimezone(MSK)
    hour, minute = (int(part) for part in str(settings["slice_time"]).split(":"))
    ahead = (int(settings["slice_weekday"]) - local.isoweekday()) % 7
    arrives = datetime.combine(local.date() + timedelta(days=ahead), time(hour, minute), MSK)
    if arrives <= local:
        arrives += timedelta(days=7)
    return [Planned(f"{DECIDE}:{arrives:%Y-%m-%d}", datetime.combine(arrives.date() - DAYS_BEFORE, REMINDER_TIME, MSK),
                    arrives)]


def build(conn, planned: Planned, _since: datetime) -> Event | None:
    ready, _blocked, _edits = _waiting(conn, feedback_settings.current(conn=conn))
    if not ready:
        return None
    admins = store.admitted(conn, admins=True)
    lately = {row[0] for row in conn.execute(
        "SELECT DISTINCT d.user_id FROM feedback_actions d JOIN feedback_actions p ON p.id = d.parent_id"
        " WHERE d.kind = %s AND p.kind = %s AND d.created_at >= %s",
        (DECISION, RULE_PROPOSAL, planned.at - DECIDED_LATELY)).fetchall()}
    return Event(DECIDE, planned.key, planned.at, [one for one in admins if one in lately] or admins, due_at=planned.until)


def _waiting(conn, settings: dict[str, Any]) -> tuple[int, int, int]:
    """Сколько ждёт: предложений, которые можно согласовать сразу или после разметки, остальных предложений и правок
    участников."""
    rows = conn.execute("SELECT id, kind FROM feedback_actions WHERE kind IN (%s, %s) AND status = %s",
                        (RULE_PROPOSAL, PARTICIPANT_EDIT, PENDING)).fetchall()
    proposals = [int(number) for number, kind in rows if kind == RULE_PROPOSAL]
    checks, shift = rule_check_store.for_proposals(proposals, conn=conn), float(settings["flow_shift_pct"])
    admissions = [rule_check_verdict.admission(checks.get(one), shift_pct=shift) for one in proposals]
    ready = sum(1 for one in admissions if one["allowed"] or one["labels_needed"])
    return ready, len(proposals) - ready, len(rows) - len(proposals)


def show(conn, row: dict[str, Any], _user_id: int, now: datetime) -> Shown | None:
    # Список, записанный до срока, это запоздавший прежний: напоминание уже о нём.
    listed = feedback_store.first_list_after(conn, row["due_at"])
    if listed is not None:
        return _after_list(listed, now)
    settings = feedback_settings.current(conn=conn)
    ready, blocked, edits = _waiting(conn, settings)
    arrives = feedback_slice.next_slice_at(now, settings, conn=conn)
    rest = f" Ещё {blocked} согласовать нельзя." if blocked else ""
    if not ready:
        if now >= row["due_at"] + AFTER:
            return None
        return Shown("Предложения правил разобраны", f"Новый список придёт {day(arrives.date())}.{rest}", state=PAST)
    what = f"{ready} {plural(ready, 'предложение', 'предложения', 'предложений')} правил"
    wait = plural(ready, "Ждёт", "Ждут", "Ждут")
    if edits:
        what, wait = f"{what} и {edits} {plural(edits, 'правка участника', 'правки участников', 'правок участников')}", "Ждут"
    expire = "нерешённое предложение устареет" if ready + blocked == 1 else "нерешённые предложения устареют"
    when = (f"{_ON[arrives.weekday()]}, {day(arrives.date())}, в {arrives.hour}:{arrives.minute:02d} придёт новый список"
            if arrives > now else "Новый список вот-вот придёт")
    return Shown(f"{wait} решения {what}", f"{when}, и {expire}.{rest}", Action("Решить", "?screen=feedback-journal"), DUE,
                 deadline=arrives)


def _after_list(listed: dict[str, Any], now: datetime) -> Shown | None:
    """Список, который пришёл в срок напоминания: сколько предложений пропало без решения. То, что он продолжил, не
    пропало, оно снова ждёт; у списков, записанных до этого счёта, продолженные неизвестны."""
    if now >= listed["finished_at"] + AFTER:
        return None
    details = listed["details"] or {}
    waited = int(details.get("carried") or 0)
    expired = int(details.get("expired", waited))
    kept = waited - expired
    if expired:
        title = (f"Без решения {plural(expired, 'устарело', 'устарели', 'устарело')} {expired}"
                 f" {plural(expired, 'предложение', 'предложения', 'предложений')} правил")
    else:
        title = "Предложения правил перешли в новый список" if kept else "Предложения правил разобраны"
    text = f"Новый список пришёл {day(listed['finished_at'].astimezone(MSK).date())}"
    if kept:
        text += f", в нём {kept} {plural(kept, 'прежнее предложение', 'прежних предложения', 'прежних предложений')}"
    return Shown(title, f"{text}.", state=PAST)

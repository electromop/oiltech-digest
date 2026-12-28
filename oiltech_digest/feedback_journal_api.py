"""HTTP API журнала ОС: вкладка «Обратная связь».

Чтение журнала и состояния среза: любая допущенная учётка (если настройка «кто видит вкладку» не закрыла её
участникам). Решения по предложениям, отмена, закрытие задачи выборки и возврат отклонённого смысла: только
администратор, остальным 403. Настроек контура и «собрать сейчас» в API нет: настройки
меняет команда на сервере, срез идёт по расписанию. Роутер подключает api.py.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from oiltech_digest import (agent_watch, feedback_cards, feedback_journal, feedback_journal_applied, feedback_rule_library,
                            feedback_rules, feedback_settings, feedback_slice, feedback_undo, feedback_waiting, feedback_week,
                            rule_check_count, rule_check_verdict)
from oiltech_digest.api_access import require_admin, require_user
from oiltech_digest.db import feedback_store
from oiltech_digest.exchange_reactions import NEGATIVE

_KINDS = ("mark", *feedback_store.TOP_KINDS)
router = APIRouter()


def _reader(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Журнал видят все допущенные; настройка контура может закрыть вкладку участникам."""
    if not tab_open_to(user):
        raise HTTPException(status_code=403, detail="Вкладку «Обратная связь» настройка контура открыла только "
                                                    "администратору")
    return user


def tab_open_to(user: dict[str, Any]) -> bool:
    """Открыта ли учётке вкладка «Обратная связь»: администратору всегда, участнику, пока её не закрыла настройка
    контура «Кто видит вкладку»."""
    if _is_admin(user):
        return True
    return feedback_settings.current()["tab_visible_to"] != "admin"


def _is_admin(user: dict[str, Any]) -> bool:
    return (user.get("role") or "user") == "admin"


@router.get("/api/feedback-journal")
def feedback_journal_entries(
    status: str | None = Query(None, max_length=20),
    showcase: str | None = Query(None, pattern="^(business|technology|other)$"),
    agent: str | None = Query(None, max_length=20),
    author: str | None = Query(None, max_length=200),
    signal_id: int | None = Query(None, ge=1),
    kind: str | None = Query(None, max_length=30),
    tab: str | None = Query(None, pattern=f"^({'|'.join(feedback_journal.TABS)})$"),
    reaction: str | None = Query(None, pattern=f"^({'|'.join(NEGATIVE)})$"),
    week: str | None = Query(None, max_length=10),
    q: str | None = Query(None, max_length=200),
    edit: str | None = Query(None, max_length=20),
    rule_kind: str | None = Query(None, pattern=f"^({'|'.join(feedback_journal.RULE_KIND_FILTER)})$"),
    verdict: str | None = Query(None, pattern=f"^({'|'.join(feedback_journal.VERDICT_FILTER)})$"),
    undone: bool = False,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0, le=100_000),
    user: dict[str, Any] = Depends(_reader),
) -> dict[str, Any]:
    """Строки журнала ОС обеих витрин, новые сверху. tab: «Применено автоматически», «Предложено
    пользователями» (правки участников), «Предложено потребителями (RAG)» (отрицательные отклики потребителя выпуска,
    только администратору), «Изменение правил агентов», «История»; общие фильтры: неделя (любой её день, «all»: без
    недели; по умолчанию текущая), витрина, агент, карточка номером или словами заголовка (q); у первой вкладки вид
    правки (edit) и «показать отменённые», у правок участников статус и автор, у откликов вид отклика (reaction), у
    списка правил вид предложения (rule_kind) и итог проверки набора его агента (verdict)."""
    if status and status not in feedback_store.STATUSES:
        raise HTTPException(status_code=422, detail=f"Неизвестный статус журнала: {status}")
    if agent and agent not in feedback_store.AGENTS:
        raise HTTPException(status_code=422, detail=f"Неизвестный агент: {agent}")
    if kind and kind not in _KINDS:
        raise HTTPException(status_code=422, detail=f"Неизвестный вид строки журнала: {kind}")
    if edit and edit not in feedback_journal_applied.EDIT_KINDS:
        raise HTTPException(status_code=422, detail=f"Неизвестный вид правки: {edit}")
    if week and week != "all":
        try:
            feedback_journal.week_bounds(week)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Неделя: день ГГГГ-ММ-ДД или all") from exc
    if tab == "consumer" and not _is_admin(user):
        # Отклики потребителя выпуска видит только администратор, как и на карточке.
        raise HTTPException(status_code=403, detail="Отклики потребителя выпуска видит только администратор")
    words = " ".join((q or "").split())
    if words.lstrip("#№").strip().isdigit():
        signal_id, words = int(words.lstrip("#№").strip()), ""
    return feedback_journal.entries(is_admin=_is_admin(user), tab=tab, status=status, showcase=showcase, agent=agent,
                                    author=(author or "").strip() or None, signal_id=signal_id, q=words or None,
                                    kind=kind, week=week, edit=edit, undone=undone, reaction=reaction,
                                    rule_kind=rule_kind, verdict=verdict, limit=limit, offset=offset)


@router.get("/api/feedback-journal/waiting")
def feedback_journal_waiting(user: dict[str, Any] = Depends(_reader)) -> dict[str, Any]:
    """«Ждут решения»: предложения правил с проверкой и отметками, предупреждения сторожа, правки участников, выборка на
    просмотр и (администратору) отклики потребителя; решённое с последнего списка правил остаётся с итогом."""
    return feedback_waiting.overview(is_admin=_is_admin(user))


@router.get("/api/feedback-journal/applied")
def feedback_journal_changes(week: str | None = Query(None, max_length=10), q: str | None = Query(None, max_length=200),
                             user: dict[str, Any] = Depends(_reader)) -> dict[str, Any]:
    """«Уже применено»: что отметки поменяли в карточках, было и стало. week: неделя (любой её день), пусто: последняя с
    изменениями; q: номер карточки или слова, ищет по всем неделям."""
    words = " ".join((q or "").split())
    number = words.lstrip("#№").strip()
    try:
        return feedback_journal_applied.listing(week=week, signal_id=int(number) if number.isdecimal() else None,
                                                q=None if number.isdecimal() else words or None, is_admin=_is_admin(user))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Неделя: день ГГГГ-ММ-ДД") from exc


@router.get("/api/feedback-journal/overview")
def feedback_journal_overview(user: dict[str, Any] = Depends(_reader)) -> dict[str, Any]:
    """Срезы, следующий по расписанию, расход и потолок; предупреждение о потолке: администратору."""
    return feedback_slice.overview(is_admin=_is_admin(user))


@router.get("/api/feedback-journal/week")
def feedback_journal_week(week: str | None = Query(None, max_length=10),
                          user: dict[str, Any] = Depends(_reader)) -> dict[str, Any]:
    """«История» по неделе: итог недели (срез, решения по предложениям правил), отклонённые смыслы с возвратом."""
    try:
        return feedback_week.summary(week, is_admin=_is_admin(user))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Неделя: день ГГГГ-ММ-ДД или all") from exc


@router.post("/api/feedback-journal/meanings/{meaning_id}/return")
def feedback_journal_return_meaning(meaning_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """«Вернуть в предложения»: отклонённый смысл снова предлагается (ждёт решения; проверку набора получит в
    следующем недельном списке)."""
    with _refusals():
        return feedback_rules.return_meaning(meaning_id, author=user.get("email"), user_id=int(user["id"]))


class ProposalDecision(BaseModel):
    decision: str = Field(pattern="^(approve|dismiss)$")
    # Предложение правила: только «Согласовать» и «Отклонить»; text не принимается (поле для понятного отказа старому
    # экрану). reason: причина согласования словами, когда проверка набора агента «эффект не виден».
    text: str | None = Field(None, max_length=1000)
    reason: str | None = Field(None, max_length=1000)


@router.post("/api/feedback-journal/proposals/{proposal_id}/decision")
def feedback_journal_decide(proposal_id: int, payload: ProposalDecision,
                            user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Решение по предложению правила или правке участника: согласованное правило система сразу выпускает новой версией
    набора правил агента, принятую правку применяет к карточке; отклонённое правило запоминается отклонённым смыслом."""
    with _refusals():
        return feedback_journal.decide(proposal_id, payload.decision, author=user.get("email"),
                                       user_id=int(user["id"]), text=payload.text, reason=payload.reason)


@router.post("/api/feedback-journal/proposals/{proposal_id}/undo")
def feedback_journal_take_back(proposal_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Взять решение назад, пока действует нынешний список: предложение правила или правка участника снова ждут."""
    with _refusals():
        return feedback_waiting.undo(proposal_id, author=user.get("email"), user_id=int(user["id"]))


class RollbackConfirm(BaseModel):
    # Откат снимает сразу несколько правил: без подтверждения на экране не идёт.
    confirm: bool = False


@router.post("/api/feedback-journal/proposals/{proposal_id}/rollback")
def feedback_journal_rollback(proposal_id: int, payload: RollbackConfirm | None = None,
                              user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Откат версии набора правил, которую выпустило согласование предложения: действует прежняя. Только с
    подтверждением: экран называет версию и правила, которые перестанут действовать."""
    if payload is None or not payload.confirm:
        raise HTTPException(status_code=409, detail="Откат нужно подтвердить: правила этой версии перестанут "
                                                    "действовать, вернуть их можно в «Истории правил»")
    with _refusals():
        return feedback_rules.rollback(proposal_id, author=user.get("email"), user_id=int(user["id"]))


class DiscrepancyLabel(BaseModel):
    key: str = Field(max_length=60)
    # Верно новое решение агента (new), прежнее (old) или оба неверны (neither: в тест не идёт).
    answer: str = Field(pattern=f"^({'|'.join(rule_check_verdict.ANSWERS)})$")


class DiscrepancyLabels(BaseModel):
    labels: list[DiscrepancyLabel] = Field(min_length=1, max_length=rule_check_count.DISCREPANCIES)


@router.post("/api/feedback-journal/checks/{check_id}/labels")
def feedback_journal_label(check_id: int, payload: DiscrepancyLabels,
                           user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Ответы на расхождения выборки потока (верно новое решение, верно прежнее, оба неверны), по одному или сразу
    несколько: сохраняются сразу, а в тест проверки набора идут, когда ответ есть у всех показанных."""
    with _refusals():
        return feedback_rules.label_discrepancies(check_id, [one.model_dump() for one in payload.labels],
                                                  author=user.get("email"))


@router.post("/api/feedback-journal/alarms/{alarm_id}/keep")
def feedback_journal_alarm_keep(alarm_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """«Оставить правила»: сдвиг в решениях агента ожидаемый, предупреждение закрывается, правила действуют дальше."""
    with _refusals():
        return agent_watch.keep(alarm_id, author=user.get("email"), user_id=int(user["id"]))


class ReactionsSeen(BaseModel):
    reactions: list[int] = Field(min_length=1, max_length=200)


@router.post("/api/feedback-journal/reactions/{signal_id}/seen")
def feedback_journal_reactions_seen(signal_id: int, payload: ReactionsSeen,
                                    user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Отклики потребителя на карточке прочитаны: из «Ждут решения» уходят, на карточке остаются."""
    with _refusals():
        feedback_waiting.read_reactions(signal_id, payload.reactions, author=user.get("email"), user_id=int(user["id"]))
    return {"ok": True}


@router.post("/api/feedback-journal/alarms/{alarm_id}/rollback")
def feedback_journal_alarm_rollback(alarm_id: int, payload: RollbackConfirm | None = None,
                                    user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """«Откатить» из тревоги сторожа решений: действующей снова становится версия набора до этой. Только с
    подтверждением: экран называет версию и правила, которые перестанут действовать."""
    if payload is None or not payload.confirm:
        raise HTTPException(status_code=409, detail="Откат нужно подтвердить: правила этой версии перестанут "
                                                    "действовать, вернуть их можно в «Истории правил»")
    with _refusals():
        return agent_watch.rollback(alarm_id, author=user.get("email"), user_id=int(user["id"]))


@router.get("/api/feedback-journal/rules")
def feedback_journal_rules(user: dict[str, Any] = Depends(_reader)) -> dict[str, Any]:
    """Правила эксперта по агентам: действующая версия набора и её правила, прежние версии."""
    return {**feedback_rules.overview(), "can_rollback": _is_admin(user)}


# Номера через запятую, не больше 60: у самого длинного правила отметок втрое меньше.
_NUMBERS = r"^\d{1,18}(,\d{1,18}){0,59}$"


@router.get("/api/feedback-journal/cards")
def feedback_journal_cards(marks: str | None = Query(None, pattern=_NUMBERS), signals: str | None = Query(None, pattern=_NUMBERS),
                           user: dict[str, Any] = Depends(_reader)) -> dict[str, Any]:
    """Боковая панель: отметки по номерам и карточки, их и названные отдельно, с тем, где карточка сейчас."""
    return feedback_cards.panel([int(one) for one in (marks or "").split(",") if one],
                                [int(one) for one in (signals or "").split(",") if one], is_admin=_is_admin(user))


# --- История правил ------------------------------------------------------------------------------


@router.get("/api/feedback-journal/library")
def feedback_rules_library(user: dict[str, Any] = Depends(_reader)) -> dict[str, Any]:
    """История правил: каждое правило один раз и что с ним сейчас (действует, убрано, заменено, отклонено, не решено)."""
    return feedback_rule_library.listing(is_admin=_is_admin(user))


@router.post("/api/feedback-journal/library/{rule_id}/remove")
def feedback_rule_remove(rule_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """«Убрать»: агент перестаёт применять правило со следующего вызова."""
    with _refusals():
        return feedback_rule_library.remove(rule_id, author=user.get("email"), user_id=int(user["id"]))


class RuleRestore(BaseModel):
    # Действующие правила, которые уступят место прежнему: экран их назвал. Замены нет: пусто.
    instead_of: list[int] = Field(default_factory=list, max_length=20)


@router.post("/api/feedback-journal/library/{rule_id}/restore")
def feedback_rule_restore(rule_id: int, payload: RuleRestore | None = None,
                          user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """«Вернуть»: прежнее правило снова действует, со следующего вызова агента и без новой проверки."""
    with _refusals():
        return feedback_rule_library.restore(rule_id, instead_of=payload.instead_of if payload else [],
                                             author=user.get("email"), user_id=int(user["id"]))


@router.post("/api/feedback-journal/library/proposals/{proposal_id}/offer")
def feedback_rule_offer(proposal_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """«В предложения»: ни разу не согласованное правило снова ждёт решения, проверку получит в следующем списке."""
    with _refusals():
        return feedback_rules.offer_again(proposal_id, author=user.get("email"), user_id=int(user["id"]))


class UndoChange(BaseModel):
    # Номер изменения в строке (кнопка «Отменить склейку», «Вернуть категорию»); нет: все действующие изменения строки.
    change: int | None = Field(None, ge=0, le=100)


@router.post("/api/feedback-journal/actions/{action_id}/undo")
def feedback_journal_undo(action_id: int, payload: UndoChange | None = None,
                          user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Отменить действие по отметке администратора или применённое улучшение: прежнее состояние карточки, целиком или
    одно изменение; итог называет последствие."""
    with _refusals():
        return feedback_journal.undo(action_id, author=user.get("email"), user_id=int(user["id"]),
                                     change=payload.change if payload else None)


class RedoChange(BaseModel):
    change: int = Field(ge=0, le=100)


@router.post("/api/feedback-journal/actions/{action_id}/redo")
def feedback_journal_redo(action_id: int, payload: RedoChange,
                          user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Применить снова отменённое изменение карточки, если её с тех пор не меняли."""
    with _refusals():
        return feedback_undo.redo(action_id, payload.change, author=user.get("email"), user_id=int(user["id"]))


@router.post("/api/feedback-journal/tasks/{action_id}/close")
def feedback_journal_close_task(action_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Задача выборки отклонённого просмотрена."""
    with _refusals():
        return feedback_journal.close_task(action_id, author=user.get("email"), user_id=int(user["id"]))


@contextmanager
def _refusals() -> Iterator[None]:
    """Отказ журнала: 404 (нет такой строки) или 409 (сейчас нельзя, причина словами)."""
    try:
        yield
    except feedback_journal.JournalNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except feedback_journal.JournalRefused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

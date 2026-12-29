"""HTTP API экрана «Обратная связь»: «Ждут решения», «Уже применено», «История правил» и карточка в боковой панели.

Читает администратор, а участник, только если раздел ему открыла настройка «кто видит вкладку». Решает, отменяет,
размечает, убирает и возвращает правила только администратор, остальным 403. Настроек контура и «собрать сейчас» в API
нет: настройки меняет команда на сервере, разбор отметок идёт по расписанию. Роутер подключает api.py.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from oiltech_digest import (agent_watch, feedback_cards, feedback_journal, feedback_journal_applied,
                            feedback_rule_library, feedback_rules, feedback_settings, feedback_undo, feedback_waiting,
                            request_guard, rule_check_count, rule_check_verdict)
from oiltech_digest.api_access import require_admin, require_user
from oiltech_digest.feedback_journal_base import JournalNotFound, JournalRefused

router = APIRouter()


def _reader(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    """Раздел видит администратор; участникам его открывает настройка контура."""
    if not tab_open_to(user):
        raise HTTPException(status_code=403, detail="Раздел «Обратная связь» открыт только администратору")
    return user


def tab_open_to(user: dict[str, Any]) -> bool:
    """Открыт ли учётке раздел «Обратная связь»: администратору всегда, участнику, если настройка контура «Кто видит
    вкладку» открыла его всем."""
    if _is_admin(user):
        return True
    return feedback_settings.current()["tab_visible_to"] != "admin"


def _is_admin(user: dict[str, Any]) -> bool:
    return (user.get("role") or "user") == "admin"


def _by(user: dict[str, Any]) -> dict[str, Any]:
    """Кто решил: автор и учётка каждой записи журнала."""
    return {"author": user.get("email"), "user_id": int(user["id"])}


@contextmanager
def _refusals() -> Iterator[None]:
    """Отказ журнала: 404 (нет такой строки) или 409 (сейчас нельзя, причина словами)."""
    try:
        yield
    except JournalNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except JournalRefused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# --- Ждут решения --------------------------------------------------------------------------------


@router.get("/api/feedback-journal/waiting")
def waiting(user: dict[str, Any] = Depends(_reader)) -> dict[str, Any]:
    """«Ждут решения»: предложения правил с проверкой и отметками, предупреждения сторожа, правки участников, выборка на
    просмотр и (администратору) отклики потребителя; решённое с последнего списка правил остаётся с итогом."""
    return feedback_waiting.overview(is_admin=_is_admin(user))


class ProposalDecision(BaseModel):
    decision: str = Field(pattern="^(approve|dismiss)$")
    # Почему согласовать правило, когда проверка набора агента не дала ответа.
    reason: str | None = Field(None, max_length=1000, pattern=request_guard.STORABLE)


@router.post("/api/feedback-journal/proposals/{proposal_id}/decision")
def decide(proposal_id: int, payload: ProposalDecision,
           user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Решение по предложению правила или правке участника: согласованное правило система сразу выпускает новой версией
    набора правил агента, принятую правку применяет к карточке; отклонённое правило запоминается отклонённым смыслом."""
    with _refusals():
        return feedback_journal.decide(proposal_id, payload.decision, reason=payload.reason, **_by(user))


@router.post("/api/feedback-journal/proposals/{proposal_id}/undo")
def take_back(proposal_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Взять решение назад, пока действует нынешний список: предложение правила или правка участника снова ждут."""
    with _refusals():
        return feedback_waiting.undo(proposal_id, **_by(user))


class DiscrepancyLabel(BaseModel):
    key: str = Field(max_length=60)
    # Верно новое решение агента (new), прежнее (old) или оба неверны (neither: в тест не идёт).
    answer: str = Field(pattern=f"^({'|'.join(rule_check_verdict.ANSWERS)})$")


class DiscrepancyLabels(BaseModel):
    labels: list[DiscrepancyLabel] = Field(min_length=1, max_length=rule_check_count.DISCREPANCIES)


@router.post("/api/feedback-journal/checks/{check_id}/labels")
def label(check_id: int, payload: DiscrepancyLabels, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Ответы на расхождения выборки потока (верно новое решение, верно прежнее, оба неверны), по одному или сразу
    несколько: сохраняются сразу, а в тест проверки набора идут, когда ответ есть у всех показанных."""
    with _refusals():
        return feedback_rules.label_discrepancies(check_id, [one.model_dump() for one in payload.labels],
                                                  author=user.get("email"))


@router.post("/api/feedback-journal/alarms/{alarm_id}/keep")
def alarm_keep(alarm_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """«Оставить правила»: сдвиг в решениях агента ожидаемый, предупреждение закрывается, правила действуют дальше."""
    with _refusals():
        return agent_watch.keep(alarm_id, **_by(user))


class RollbackConfirm(BaseModel):
    # Откат снимает сразу несколько правил: без подтверждения на экране не идёт.
    confirm: bool = False


@router.post("/api/feedback-journal/alarms/{alarm_id}/rollback")
def alarm_rollback(alarm_id: int, payload: RollbackConfirm | None = None,
                   user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """«Откатить» из предупреждения сторожа: действующей снова становится версия набора до сдвига. Только с
    подтверждением: экран называет, сколько правил перестанет действовать."""
    if payload is None or not payload.confirm:
        raise HTTPException(status_code=409, detail="Откат нужно подтвердить: правила этой версии перестанут "
                                                    "действовать, вернуть их можно в «Истории правил»")
    with _refusals():
        return agent_watch.rollback(alarm_id, **_by(user))


class ReactionsSeen(BaseModel):
    reactions: list[int] = Field(min_length=1, max_length=200)


@router.post("/api/feedback-journal/reactions/{signal_id}/seen")
def reactions_seen(signal_id: int, payload: ReactionsSeen,
                   user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Отклики потребителя на карточке прочитаны: из «Ждут решения» уходят, на карточке остаются."""
    with _refusals():
        feedback_waiting.read_reactions(signal_id, payload.reactions, **_by(user))
    return {"ok": True}


@router.post("/api/feedback-journal/tasks/{action_id}/close")
def close_task(action_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Выборка отклонённого просмотрена."""
    with _refusals():
        return feedback_journal.close_task(action_id, **_by(user))


# --- Уже применено -------------------------------------------------------------------------------


@router.get("/api/feedback-journal/applied")
def applied(week: str | None = Query(None, max_length=10),
            q: str | None = Query(None, max_length=200, pattern=request_guard.STORABLE),
            user: dict[str, Any] = Depends(_reader)) -> dict[str, Any]:
    """«Уже применено»: что отметки поменяли в карточках, было и стало. week: неделя (любой её день), пусто: последняя
    с изменениями; q: номер карточки или слова, ищет по всем неделям."""
    words = " ".join((q or "").split())
    number = words.lstrip("#№").strip()
    try:
        return feedback_journal_applied.listing(week=week, signal_id=int(number) if number.isdecimal() else None,
                                                q=None if number.isdecimal() else words or None, is_admin=_is_admin(user))
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail="Неделя: день ГГГГ-ММ-ДД") from exc


class UndoChange(BaseModel):
    # Номер изменения в строке; нет: все действующие изменения строки.
    change: int | None = Field(None, ge=0, le=100)


@router.post("/api/feedback-journal/actions/{action_id}/undo")
def undo(action_id: int, payload: UndoChange | None = None,
         user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Отменить изменение карточки: прежнее состояние, целиком или одно изменение; итог называет последствие."""
    with _refusals():
        return feedback_undo.undo(action_id, change=payload.change if payload else None, **_by(user))


class RedoChange(BaseModel):
    change: int = Field(ge=0, le=100)


@router.post("/api/feedback-journal/actions/{action_id}/redo")
def redo(action_id: int, payload: RedoChange, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """Применить снова отменённое изменение карточки, если её с тех пор не меняли."""
    with _refusals():
        return feedback_undo.redo(action_id, payload.change, **_by(user))


# --- История правил ------------------------------------------------------------------------------


@router.get("/api/feedback-journal/library")
def library(user: dict[str, Any] = Depends(_reader)) -> dict[str, Any]:
    """История правил: каждое правило один раз и что с ним сейчас (действует, убрано, заменено, отклонено, не
    решено)."""
    return feedback_rule_library.listing(is_admin=_is_admin(user))


@router.post("/api/feedback-journal/library/{rule_id}/remove")
def rule_remove(rule_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """«Убрать»: агент перестаёт применять правило со следующего вызова."""
    with _refusals():
        return feedback_rule_library.remove(rule_id, **_by(user))


class RuleRestore(BaseModel):
    # Действующие правила, которые уступят место прежнему: экран их назвал. Замены нет: пусто.
    instead_of: list[int] = Field(default_factory=list, max_length=20)


@router.post("/api/feedback-journal/library/{rule_id}/restore")
def rule_restore(rule_id: int, payload: RuleRestore | None = None,
                 user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """«Вернуть»: прежнее правило снова действует, со следующего вызова агента и без новой проверки."""
    with _refusals():
        return feedback_rule_library.restore(rule_id, instead_of=payload.instead_of if payload else [], **_by(user))


@router.post("/api/feedback-journal/library/proposals/{proposal_id}/offer")
def rule_offer(proposal_id: int, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    """«В предложения»: ни разу не согласованное правило снова ждёт решения, проверку получит в следующем списке."""
    with _refusals():
        return feedback_rules.offer_again(proposal_id, **_by(user))


# --- Карточка и отметка в боковой панели ---------------------------------------------------------

# Номера через запятую, не больше 60: длинный список экран спрашивает частями.
_NUMBERS = r"^\d{1,18}(,\d{1,18}){0,59}$"


@router.get("/api/feedback-journal/cards")
def cards(marks: str | None = Query(None, pattern=_NUMBERS), signals: str | None = Query(None, pattern=_NUMBERS),
          user: dict[str, Any] = Depends(_reader)) -> dict[str, Any]:
    """Боковая панель: отметки по номерам и карточки, их и названные отдельно, с тем, где карточка сейчас."""
    return feedback_cards.panel([int(one) for one in (marks or "").split(",") if one],
                                [int(one) for one in (signals or "").split(",") if one], is_admin=_is_admin(user))

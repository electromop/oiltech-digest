"""Отрицательные отклики потребителя выпуска по карточкам: «Не про нефтесервис», «Ошибка в карточке», «Не новое»,
«Мало фактов», принятые точкой обмена; положительные («Сохранить», «В работу», «В выгрузку», «Полезный сигнал») сюда не
попадают.

Отклик относится к корню склейки своего сигнала. Снятый отклик гасит поставленный раньше того же вида на той же
карточке (автора у отклика нет, пару находит вид): в счёт идут только те, что стоят. Читатели: вход разметки сигнала
агентом ОС (отклик рядом с отметками людей платформы, без автора, с ролью «сотрудник потребителя»; цитатой служит
подпись кнопки), основание прежних предложений по карточке в журнале ОС (их писал прежний недельный разбор) и вкладка
«Предложено потребителями (RAG)» (consumer_reactions_journal). Карточку отклик сам не меняет. В эталон ОС отклики не
входят: он строится из журнала отметок ОС.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from oiltech_digest.db import connection, exchange_reactions_store
from oiltech_digest.exchange_reactions import LABELS, NEGATIVE

ROLE = "сотрудник потребителя"


def _standing(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Отклики, которые стоят: снятый гасит поставленный раньше того же вида у той же карточки."""
    stacks: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for row in rows:
        key = (int(row["root"]), str(row["reaction"]))
        if row["placed"]:
            stacks.setdefault(key, []).append(row)
        elif stacks.get(key):
            stacks[key].pop()
    return sorted((row for stack in stacks.values() for row in stack), key=lambda row: int(row["id"]))


def standing(since: datetime, until: datetime, kinds: Sequence[str] = NEGATIVE) -> list[dict[str, Any]]:
    """Отклики видов kinds, принятые в окне (since, until], которые стоят, с корнем склейки их сигнала."""
    with connection.get_connection() as conn:
        return _standing(exchange_reactions_store.accepted_between(conn, kinds, since, until))


def for_signals(signal_ids: Sequence[int], since: datetime, until: datetime) -> dict[int, list[dict[str, Any]]]:
    """Отрицательные отклики окна по карточкам (корням склейки): номер, вид, день."""
    found: dict[int, list[dict[str, Any]]] = {int(one): [] for one in signal_ids}
    for row in standing(since, until):
        if int(row["root"]) in found:
            found[int(row["root"])].append(row)
    return found


def payload(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Отклики в пакете задачи для воркера: без автора и метки источника, только роль, день и подпись кнопки."""
    return [{"id": int(row["id"]), "role": ROLE, "day": str(row["day"]), "reaction": LABELS[row["reaction"]]}
            for row in rows]


def label(row: dict[str, Any]) -> str:
    """Подпись кнопки отклика: текст, из которого берётся цитата."""
    return LABELS.get(str(row.get("reaction") or ""), "")


def basis(reaction_ids: Sequence[int]) -> dict[int, dict[str, Any]]:
    """Отклики по номерам для журнала ОС: основание предложения отдельным списком рядом с отметками."""
    with connection.get_connection() as conn:
        rows = exchange_reactions_store.by_id(conn, reaction_ids)
    return {one: {"id": one, "role": ROLE, "reaction": LABELS.get(row["reaction"], row["reaction"]),
                  "day": str(row["day"]), "signal_id": int(row["signal_id"])} for one, row in rows.items()}

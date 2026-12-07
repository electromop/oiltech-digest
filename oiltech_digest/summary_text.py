"""Суть сигнала: длина и начало.

Суть одна, не длиннее MAX_CHARS знаков, главное сначала. Её начало, самый длинный префикс целых предложений не
длиннее LEAD_MAX_CHARS, печатают выпуск (PDF, DOCX, письмо) и канал сигналов; карточка, пакет потребителю и выгрузка
подборки показывают суть целиком. Длину держит код, а не модель: при записи итога «Сути» текст длиннее MAX_CHARS
обрезается по целым предложениям (capped), повторного вызова модели нет.
"""

from __future__ import annotations

import re

MAX_CHARS = 600
LEAD_MAX_CHARS = 330

# Конец предложения: точка, вопрос, восклицание или многоточие (можно с закрывающей кавычкой или скобкой), пробел и
# начало следующего с заглавной буквы, цифры или открывающей кавычки. Строчная буква после точки конца не даёт:
# «млн. т», «т. е.» предложение не рвут.
_BOUNDARY = re.compile(r"(?<=[.!?…])[»\"')]*\s+(?=[A-ZА-ЯЁ0-9«\"(])")


def _folded(text: str | None) -> str:
    return " ".join((text or "").split())


def sentences(text: str | None) -> list[str]:
    """Предложения сути по порядку; пробелы внутри сведены к одному."""
    folded = _folded(text)
    if not folded:
        return []
    parts, start = [], 0
    for match in _BOUNDARY.finditer(folded):
        parts.append(folded[start:match.start()] + folded[match.start():match.end()].rstrip())
        start = match.end()
    parts.append(folded[start:])
    return [part for part in parts if part]


def _prefix(parts: list[str], limit: int) -> str:
    """Самый длинный префикс целых предложений не длиннее limit; пусто, если не входит и первое."""
    taken = ""
    for part in parts:
        joined = f"{taken} {part}" if taken else part
        if len(joined) > limit:
            break
        taken = joined
    return taken


def clipped(text: str, limit: int) -> str:
    """Текст длиннее limit: обрезка по слову с многоточием, вместе с ним не длиннее limit."""
    cut = text[: limit - 1].rstrip(" ,;:-")
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut + "…"


def prefix(text: str | None, limit: int) -> str:
    """Целые предложения, сколько входит в limit знаков; первое предложение длиннее: обрезка по слову (clipped)."""
    folded = _folded(text)
    if len(folded) <= limit:
        return folded
    parts = sentences(folded)
    return _prefix(parts, limit) or clipped(parts[0] if parts else folded, limit)


def lead(text: str | None) -> str:
    """Начало сути: самый длинный префикс целых предложений не длиннее LEAD_MAX_CHARS; первое предложение длиннее:
    оно целиком."""
    parts = sentences(text)
    if not parts:
        return ""
    return _prefix(parts, LEAD_MAX_CHARS) or parts[0]


def capped(text: str | None) -> str:
    """Суть не длиннее MAX_CHARS: целыми предложениями; первое предложение длиннее: обрезка по слову с многоточием."""
    return prefix(text, MAX_CHARS)

"""Строки книг Excel из данных людей: текст остаётся текстом.

openpyxl записывает строку, которая начинается с «=», формулой. Заголовок сигнала, имя человека или источника пишут
люди, поэтому такая строка в выгрузке открылась бы формулой (ссылка наружу, вычисление). Все выгрузки пишут строки
листа через append_text_row."""

from __future__ import annotations

from typing import Any


def append_text_row(sheet, row: list[Any]) -> None:
    """Добавить строку в лист: каждая строковая ячейка записывается текстом."""
    sheet.append(row)
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"

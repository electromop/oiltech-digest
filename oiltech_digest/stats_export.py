"""Выгрузка экрана «Статистика» в Excel: те же числа за тот же период, лист на каждый блок экрана.

Книга собирается из ответа db/analytics.period_stats, поэтому экран и выгрузка не расходятся. Имена людей, источников и
обществ пришли от людей: строка, которая начинается с «=», в ячейке остаётся текстом и формулой не становится."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from oiltech_digest.db import analytics

HEADER_FILL = PatternFill("solid", fgColor="E8EEF5")
BOLD = Font(bold=True)
UNIT_LABELS = {"hour": "час", "day": "день", "week": "неделя (с понедельника)", "month": "месяц"}


def filename(data: dict[str, Any]) -> str:
    period = data["period"]
    return f"statistika_{period['since']}_{period['until']}.xlsx"


def _ru(day: str) -> str:
    return date.fromisoformat(day[:10]).strftime("%d.%m.%Y")


def _sheet(book: Workbook, title: str, header: list[str], rows: list[list[Any]], *, widths: list[int] | None = None,
           total: list[Any] | None = None):
    sheet = book.create_sheet(title)
    sheet.append(header)
    for cell in sheet[1]:
        cell.font, cell.fill = BOLD, HEADER_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    for row in rows:
        _append(sheet, row)
    if total is not None:
        _append(sheet, total)
        for cell in sheet[sheet.max_row]:
            cell.font = BOLD
    for index, width in enumerate(widths or [], start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    sheet.freeze_panes = "A2"
    return sheet


def _append(sheet, row: list[Any]) -> None:
    sheet.append(row)
    for cell in sheet[sheet.max_row]:
        # Текст из базы (имя, источник, общество) не становится формулой, даже если начинается с «=».
        if isinstance(cell.value, str):
            cell.data_type = "s"


def _money(value: float) -> float:
    return round(float(value), 2)


def workbook(data: dict[str, Any]) -> bytes:
    period, signals, people, costs = data["period"], data["signals"], data["people"], data["costs"]
    total, before = signals["total"], signals["previous"]
    shown = total["technology"] + total["business"]
    in_digest = total["digest_technology"] + total["digest_business"]
    book = Workbook()
    book.remove(book.active)

    summary = [
        ["Период", f"{_ru(period['since'])} - {_ru(period['until'])}",
         f"{_ru(period['previous']['since'])} - {_ru(period['previous']['until'])}"],
        ["Пришло сигналов", total["arrived"], before["arrived"]],
        *[[f"  {label}", total[key], before[key]] for key, label in analytics.ORIGINS.items()],
        ["Отобрано в витрины", shown, before["technology"] + before["business"]],
        *[[f"  {label}", total[key], before[key]] for key, label in analytics.SHOWCASES.items()],
        ["Из них в дайджесте", in_digest, before["digest_technology"] + before["digest_business"]],
        ["Работали, человек", people["worked"], people["previous_worked"]],
        ["Допущенных учёток", people["admitted"], None],
        ["Действий людей", people["totals"]["total"], people["previous_total"]],
        ["Затраты, ₽", _money(costs["total_rub"]), _money(costs["previous_total_rub"])],
        ["  Расход ИИ, ₽", _money(costs["ai_rub"]), None],
        ["  Сбор LinkedIn, ₽", _money(costs["apify_rub"]), None],
        ["  Серверы, ₽", _money(costs["servers_rub"]), None],
        ["Бюджет ИИ за период, ₽", _money(costs["budget_rub"]), None],
        ["Курс, ₽ за $", costs["rate"]["usd_rub"], f"{costs['rate']['source']}, {costs['rate']['date'] or 'дата неизвестна'}"],
    ]
    _sheet(book, "Сводка", ["Показатель", "За период", "Прошлый период"], summary, widths=[30, 24, 24])

    action_labels = list(analytics.ACTIONS.values())
    _sheet(book, "Участники", ["Участник", "Общество", *action_labels, "Всего"],
           [[row["person"], row["society"] or "", *[row[kind] for kind in analytics.ACTIONS], row["total"]]
            for row in people["rows"]],
           widths=[40, 24, 18, 14, 18, 12, 10],
           total=["Всего", "", *[people["totals"][kind] for kind in analytics.ACTIONS], people["totals"]["total"]])

    groups = analytics.VERDICT_GROUPS
    _sheet(book, "Оценки", ["Группа", "Оценка", "Отметок"],
           [[groups.get(row["group"], row["group"]), row["label"], row["count"]] for row in data["verdicts"]],
           widths=[18, 28, 12], total=["Всего", "", sum(row["count"] for row in data["verdicts"])])

    _sheet(book, "Затраты", ["Статья", "Вызовов", "$", "₽"],
           [[row["label"], row["calls"], _money(row["cost_usd"]), _money(row["cost_rub"])] for row in costs["areas"]]
           + [["Сбор LinkedIn (Apify)", costs["apify_runs"], _money(costs["apify_usd"]), _money(costs["apify_rub"])],
              ["Серверы платформы", None, None, _money(costs["servers_rub"])]],
           widths=[36, 12, 12, 14], total=["Итого", None, None, _money(costs["total_rub"])])

    series_columns = [
        *[(f"Пришло: {label}", signals["series"][key]) for key, label in analytics.ORIGINS.items()],
        *[(f"Отобрано: {label}", signals["series"][key]) for key, label in analytics.SHOWCASES.items()],
        ("В дайджесте", [a + b for a, b in zip(signals["series"]["digest_technology"],
                                               signals["series"]["digest_business"])]),
        *[(label, people["series"][kind]) for kind, label in analytics.ACTIONS.items()],
        ("Работали, человек", people["series"]["people"]),
        ("Расход ИИ, ₽", [_money(value) for value in costs["series"]["ai_rub"]]),
        ("Сбор LinkedIn, ₽", [_money(value) for value in costs["series"]["apify_rub"]]),
        *[(f"Интерес: {label}", data["interest"]["series"][place]) for place, label in analytics.PLACES.items()],
    ]
    unit = UNIT_LABELS.get(period["unit"], period["unit"])
    _sheet(book, "Динамика", [f"Начало ({unit})", *[name for name, _values in series_columns]],
           [[bucket.replace("T", " "), *[values[index] for _name, values in series_columns]]
            for index, bucket in enumerate(data["buckets"])],
           widths=[18, *[16] * len(series_columns)])

    feed = data["feed"]
    steps = [("Собрано", "collected"), ("Релевантно", "relevant"), ("Суть и перевод готовы", "summarized"),
             (f"Сильный сигнал, балл от {feed['score_thresholds']['strong']}", "strong"),
             (f"Топ, балл от {feed['score_thresholds']['top']}", "top"), ("Отобрано в дайджест", "digest_selected"),
             ("Отклонено", "rejected"), ("Англоязычных", "en"), ("С полным текстом", "full_text"),
             ("Перепечаток скрыто", "reprints"), ("Скрыто как шум", "hidden"),
             ("Источников дали материалы", "sources_active"), ("Источников дали релевантное", "sources_relevant"),
             ("Источников дали сильный сигнал", "sources_strong"), ("Источников включено", "sources_enabled"),
             ("Выгрузок дайджеста", "digest_exports")]
    hours = [("Время до сигнала, медиана, ч", feed["speed_p50_hours"]),
             ("Время до сигнала, 90%, ч", feed["speed_p90_hours"])]
    _sheet(book, "Лента", ["Показатель", "Значение"],
           [[label, feed[key]] for label, key in steps]
           + [[label, None if value is None else round(float(value), 1)] for label, value in hours],
           widths=[36, 14])

    _sheet(book, "Источники", ["Источник", "Собрано", "Релевантно", "Сильных"],
           [[row["source"], row["collected"], row["relevant"], row["strong"]] for row in data["sources"]],
           widths=[40, 12, 12, 12])
    _sheet(book, "Темы", ["Тема", *analytics.SHOWCASES.values()],
           [[row["theme"], row["technology"], row["business"]] for row in data["themes"]], widths=[44, 22, 16])
    _sheet(book, "Интерес", ["Действие", "Раз", "Людей"],
           [[row["label"], row["count"], row["people"]] for row in data["interest"]["kinds"]], widths=[32, 10, 10])
    _sheet(book, "Общества", ["Общество", "Людей", "Действий"],
           [[row["society"], row["people"], row["actions"]] for row in data["societies"]], widths=[36, 10, 12])

    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()

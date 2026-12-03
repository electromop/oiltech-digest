"""Настройки контура ОС: хранятся в базе и действуют без выката. С экрана сняты: читает и
меняет их команда на сервере (cli feedback-settings).

Хранение: строка на сохранение (feedback_settings), действует последняя поверх умолчаний кода; прежние строки остаются
историей, кто и когда что менял. Журнал ОС и недельный срез читают расписание, окно похожих отметок, порог улучшения
карточки, срок жизни предложения, выборку отклонённого, кто видит вкладку, значок, модель разбора и потолок расходов;
правила эксперта и автопроверка: пороги правила, объём проверки, выборку потока и порог её сдвига, проверки «Сути и
перевода» и «Поиска», проверку набора и «правило эксперта главнее инструкции»; сторож решений агента: окно, кратность
сдвига и минимум решений. Итог проверки считает тест Макнемара: прежние «совет по перевесу» и «мало данных» сняты.

ВНИМАНИЕ про тесты: соединение: `connection.get_connection()` атрибутом модуля: изоляция тестов держится на подмене
этого атрибута.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from psycopg.types.json import Json

from oiltech_digest import config
from oiltech_digest.db import connection

# Модель разбора ОС: только линейка gpt-6 (правило владельца 07.11) и только с известной ставкой, иначе потолок
# расходов считал бы её по ставке по умолчанию.
_MODEL_RE = re.compile(r"gpt-6(\.\d+)?(-[a-z0-9]+)*")
_TIME_RE = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


@dataclass(frozen=True)
class Setting:
    key: str
    label: str
    kind: str  # int, number, bool, time, choice, model
    default: Any
    low: float | None = None
    high: float | None = None
    choices: tuple[tuple[str, str], ...] = ()


REASONING = (("low", "низкий"), ("medium", "средний"), ("high", "высокий"))
WEEKDAYS = (("1", "понедельник"), ("2", "вторник"), ("3", "среда"), ("4", "четверг"), ("5", "пятница"),
            ("6", "суббота"), ("7", "воскресенье"))

SETTINGS: tuple[Setting, ...] = (
    Setting("slice_weekday", "День недельного среза", "choice", "1", choices=WEEKDAYS),
    Setting("slice_time", "Время недельного среза, МСК", "time", "09:00"),
    Setting("similar_window_days", "Окно похожих отметок, дней", "int", 30, 1, 365),
    # Недельный список правил: ошибка одного смысла на стольких разных карточках за 30 дней (у перевода термина свой).
    Setting("rule_threshold_cards", "Порог правила агенту: разных карточек с ошибкой одного смысла", "int", 3, 1, 50),
    Setting("rule_threshold_terms", "Порог правила о переводе термина: карточек", "int", 1, 1, 50),
    Setting("proposal_lifetime_days", "Срок жизни предложения по карточке без решения, дней", "int", 30, 1, 365),
    # ОС v2: правка участника без решения администратора дольше срока: «устарело», карточку не меняет.
    Setting("participant_edit_days", "Срок правки участника без решения, дней", "int", 30, 1, 365),
    Setting("autocheck_rows", "Объём автопроверки: строк эталона ОС", "int", 150, 10, 1000),
    # Проверка набора при сборке списка: случайные решения агента за неделю; сдвиг больше порога при «эффект не
    # виден» требует разметки расхождений администратором до согласования.
    Setting("flow_sample_size", "Выборка потока: решений агента за неделю", "int", 100, 1, 1000),
    Setting("flow_shift_pct", "Порог сдвига выборки потока, % решений", "number", 5, 0, 100),
    # Сторож решений агента: доли решений на действующей версии набора против стольких дней до неё.
    Setting("watch_days", "Сторож решений: дней до версии набора для сравнения", "int", 14, 1, 90),
    Setting("watch_ratio", "Сторож решений: тревога, если доля изменилась больше чем во столько раз", "number", 1.5,
            1.01, 10),
    Setting("watch_min_decisions", "Сторож решений: не меньше решений в каждом окне", "int", 20, 1, 10000),
    Setting("summary_check_edits", "Проверка «Сути и перевода»: последних правок «было / стало»", "int", 20, 1, 200),
    Setting("search_check_topics", "Проверка «Поиска»: тем повторного поиска", "int", 1, 1, 13),
    Setting("search_check_days", "Проверка «Поиска»: дней повторного поиска", "int", 7, 1, 30),
    Setting("set_check_monthly", "Проверка всего набора правил в первый понедельник месяца", "bool", True),
    Setting("rejected_sample_size", "Выборка отклонённого «Отбором» в первый понедельник месяца, публикаций", "int",
            20, 0, 200),
    Setting("expert_rule_priority", "При противоречии правило эксперта главнее основной инструкции", "bool", True),
    Setting("tab_visible_to", "Кто видит вкладку «Обратная связь»", "choice", "all",
            choices=(("all", "все допущенные"), ("admin", "только администратор"))),
    Setting("card_badge", "Значок «ждёт решения в журнале» на карточке", "bool", True),
    Setting("removed_visible_to", "Кто видит раздел «Убрано людьми»", "choice", "admin",
            choices=(("admin", "только администратор"), ("all", "все допущенные"))),
    Setting("review_model", "Модель недельного сведения (агент ОС)", "model", "gpt-6-sol"),
    Setting("review_reasoning", "Уровень рассуждения недельного сведения", "choice", "medium", choices=REASONING),
    Setting("monthly_ceiling_usd", "Потолок расходов контура в месяц, $", "number", 80, 0, 10000),
    # ОС v2: задачи моделей по отметке администратора. Модели выбирает проверка на эталоне
    # (feedback-marks-exam); до неё: подгонка на модели сути, агент ОС на модели разбора.
    Setting("mark_calls_per_day", "Предохранитель: задач моделей по отметкам за сутки, не больше", "int", 500, 0,
            100000),
    Setting("fit_model", "Модель подгонки текста человека («Суть и перевод»)", "model", "gpt-6.1-terra"),
    Setting("fit_reasoning", "Уровень рассуждения подгонки текста", "choice", "low", choices=REASONING),
    Setting("agent_model", "Модель агента ОС по отметке (атрибуты из рекомендаций, разметка сигнала)", "model",
            "gpt-6-sol"),
    Setting("agent_reasoning", "Уровень рассуждения агента ОС по отметке", "choice", "low", choices=REASONING),
)
_BY_KEY = {setting.key: setting for setting in SETTINGS}


def defaults() -> dict[str, Any]:
    return {setting.key: setting.default for setting in SETTINGS}


def current() -> dict[str, Any]:
    """Действующие настройки: последняя сохранённая строка поверх умолчаний. Ключ, которого код уже не знает, и
    значение, которое стало неверным, не действуют: вместо них умолчание."""
    with connection.get_connection() as conn:
        row = conn.execute("SELECT values_json FROM feedback_settings ORDER BY id DESC LIMIT 1").fetchone()
    stored = row[0] if row and isinstance(row[0], dict) else {}
    values = defaults()
    for key, value in stored.items():
        setting = _BY_KEY.get(key)
        if setting is None:
            continue
        try:
            values[key] = _checked(setting, value)
        except ValueError:
            continue
    return values


def save(changes: dict[str, Any], *, author: str | None) -> dict[str, Any]:
    """Сохранить правку администратора поверх действующих: новой строкой. ValueError: незнакомая настройка или неверное
    значение, словами для ответа; ничего не сохранено."""
    unknown = sorted(set(changes) - set(_BY_KEY))
    if unknown:
        raise ValueError(f"Нет такой настройки контура: {', '.join(unknown)}")
    values = current()
    for key, value in changes.items():
        values[key] = _checked(_BY_KEY[key], value)
    with connection.get_connection() as conn:
        conn.execute("INSERT INTO feedback_settings (values_json, author) VALUES (%s, %s)", (Json(values), author))
        conn.commit()
    return values


def describe() -> list[dict[str, Any]]:
    """Состав настроек для экрана: подпись, вид значения, пределы, варианты и умолчание."""
    return [{"key": setting.key, "label": setting.label, "kind": setting.kind, "default": setting.default,
             "low": setting.low, "high": setting.high,
             "choices": [{"value": value, "label": label} for value, label in setting.choices]}
            for setting in SETTINGS]


def _checked(setting: Setting, value: Any) -> Any:
    label = f"«{setting.label}»"
    if setting.kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"{label}: да или нет")
        return value
    if setting.kind in ("int", "number"):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ValueError(f"{label}: нужно число")
        if setting.kind == "int" and float(value) != int(value):
            raise ValueError(f"{label}: нужно целое число")
        number = int(value) if setting.kind == "int" else round(float(value), 2)
        if (setting.low is not None and number < setting.low) or (setting.high is not None and number > setting.high):
            raise ValueError(f"{label}: от {setting.low:g} до {setting.high:g}")
        return number
    text = " ".join(str(value or "").split())
    if setting.kind == "time":
        if not _TIME_RE.fullmatch(text):
            raise ValueError(f"{label}: время ЧЧ:ММ, например 09:00")
        return text
    if setting.kind == "choice":
        if text not in {choice for choice, _ in setting.choices}:
            raise ValueError(f"{label}: одно из {', '.join(label for _, label in setting.choices)}")
        return text
    if setting.kind == "model":
        if not _MODEL_RE.fullmatch(text) or not any(text.startswith(prefix) for prefix in config.OPENAI_MODEL_PRICES
                                                     if prefix.startswith("gpt-6")):
            raise ValueError(f"{label}: только модель линейки gpt-6 с известной ценой, например gpt-6-sol")
        return text
    raise ValueError(f"{label}: неизвестный вид настройки")

"""Учётка человека: имя, общество, тема; список обществ, который ведёт администратор.

Имя необязательное: где платформа показывает автора, там имя, без имени почта (author_sql). В сообщения Telegram почта
не уходит никогда: там имя или «коллега» (public_name)."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from psycopg import errors as pg_errors
from psycopg.rows import dict_row

from oiltech_digest.db import connection

TIMEZONE_MAX = 64
NAME_MAX = 80
SOCIETY_MAX = 120
THEMES = ("system", "light", "dark")
# Слово для человека без имени в сообщениях Telegram.
COLLEAGUE = "коллега"


class InvalidProfile(ValueError):
    """Поле учётки не принято; текст для человека."""


class SocietyExists(ValueError):
    """Общество с таким именем уже есть."""


def author_sql(user_alias: str = "u", fallback: str | None = None) -> str:
    """Автор на экранах платформы: имя учётки, без имени почта, без учётки запасное поле (имя автора материала)."""
    parts = [f"NULLIF(btrim({user_alias}.display_name), '')", f"{user_alias}.email"]
    if fallback:
        parts.append(fallback)
    return f"COALESCE({', '.join(parts)})"


def author_name(user: dict[str, Any]) -> str:
    """То же правило в Python (author_sql): имя учётки, без имени почта."""
    return " ".join(str(user.get("display_name") or "").split()) or str(user.get("email") or "")


def admin_author_sql(user_alias: str = "u", fallback: str | None = None) -> str:
    """Автор на экранах для администратора: «Имя (почта)», без имени почта, без учётки запасное поле. Имя человек задаёт
    сам, оно может совпасть с чужим; почта рядом: подпись, которую не подменить."""
    name = f"NULLIF(btrim({user_alias}.display_name), '')"
    parts = [f"{name} || ' (' || {user_alias}.email || ')'", f"{user_alias}.email"]
    if fallback:
        parts.append(fallback)
    return f"COALESCE({', '.join(parts)})"


def public_name(display_name: str | None) -> str:
    """Как назвать человека в сообщении Telegram: имя или «коллега», почта никогда."""
    name = " ".join((display_name or "").split())
    return name or COLLEAGUE


def clean_text(value: str | None, *, maximum: int, what: str) -> str:
    """Строка без управляющих и невидимых знаков, пробелы схлопнуты; длиннее предела: InvalidProfile."""
    text = " ".join(str(value or "").split())
    if any(unicodedata.category(char).startswith("C") for char in text):
        raise InvalidProfile(f"{what}: только видимые знаки")
    if re.search(r"[<>]", text):
        raise InvalidProfile(f"{what}: без знаков < и >")
    if len(text) > maximum:
        raise InvalidProfile(f"{what}: не длиннее {maximum} знаков")
    return text


# Латинские буквы, похожие на русские, в ключе сравнения русские: «Мaрия» с латинской «a» совпадает с «Мария». Регистр
# снимает casefold в Python, поэтому сравнение не зависит от локали базы.
_LOOKALIKE_UPPER = str.maketrans("ABCEHKMOPTXY", "АВСЕНКМОРТХУ")
_LOOKALIKE_LOWER = str.maketrans("aceopxykё", "асеорхуке")


def _name_key(value: str) -> str:
    return " ".join(value.translate(_LOOKALIKE_UPPER).casefold().translate(_LOOKALIKE_LOWER).split())


def _check_name_is_own(user_id: int, name: str) -> None:
    """Имя подписывает отметки и правки вместо почты: в нём нет «@», и оно не совпадает с именем другой учётки (без
    учёта регистра, пробелов и похожих латинских букв). Иначе участник подписался бы как эксперт."""
    if "@" in name:
        raise InvalidProfile("Имя: без знака @, почта в имя не пишется")
    key = _name_key(name)
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute("SELECT display_name FROM users WHERE id <> %s AND display_name IS NOT NULL", (user_id,))
        names = [row["display_name"] for row in cur.fetchall()]
    if any(_name_key(str(other)) == key for other in names):
        raise InvalidProfile("Имя: такое уже у другой учётки, выберите другое")


def profile(user_id: int) -> dict[str, Any] | None:
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(
            """
            SELECT u.id, u.email, u.role, u.display_name, u.society_id, s.name AS society, u.theme, u.timezone,
                   l.tg_user_id IS NOT NULL AS telegram_linked, l.tg_username AS telegram_username,
                   l.linked_at AS telegram_linked_at
            FROM users u
            LEFT JOIN societies s ON s.id = u.society_id
            LEFT JOIN telegram_links l ON l.user_id = u.id
            WHERE u.id = %s
            """,
            (user_id,),
        )
        row = cur.fetchone()
    return dict(row) if row else None


def update_profile(user_id: int, changes: dict[str, Any]) -> dict[str, Any] | None:
    """Записать имя, общество, тему или часовой пояс (только переданные поля). Пустое имя стирает имя; society_id None
    снимает общество; чужое значение: InvalidProfile. Часовой пояс шлёт кабинет с устройства (имя из базы поясов, например
    Europe/Moscow): по нему бот молчит ночью."""
    fields: dict[str, Any] = {}
    if "display_name" in changes:
        fields["display_name"] = clean_text(changes["display_name"], maximum=NAME_MAX, what="Имя") or None
        if fields["display_name"]:
            _check_name_is_own(user_id, fields["display_name"])
    if "theme" in changes:
        if changes["theme"] not in THEMES:
            raise InvalidProfile("Тема: как в системе, светлая или тёмная")
        fields["theme"] = changes["theme"]
    if "timezone" in changes:
        fields["timezone"] = _timezone(changes["timezone"])
    with connection.get_connection() as conn:
        if "society_id" in changes:
            society_id = changes["society_id"]
            if society_id is not None:
                found = conn.execute("SELECT 1 FROM societies WHERE id = %s", (int(society_id),)).fetchone()
                if found is None:
                    raise InvalidProfile("Общество не из списка")
            fields["society_id"] = society_id
        if fields:
            assignments = ", ".join(f"{column} = %s" for column in fields)
            conn.execute(f"UPDATE users SET {assignments}, updated_at = now() WHERE id = %s",
                         (*fields.values(), user_id))
            conn.commit()
    return profile(user_id)


def _timezone(value: Any) -> str:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    name = str(value or "").strip()
    if not name or len(name) > TIMEZONE_MAX or name.startswith(("/", ".")) or ".." in name:
        raise InvalidProfile("Часовой пояс: имя из базы поясов, например Europe/Moscow")
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise InvalidProfile("Часовой пояс: имя из базы поясов, например Europe/Moscow") from None
    return name


# --- общества ------------------------------------------------------------------------------------------------------


def societies() -> list[dict[str, Any]]:
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(
            """
            SELECT s.id, s.name, s.created_at, count(u.id) AS members
            FROM societies s LEFT JOIN users u ON u.society_id = s.id
            GROUP BY s.id ORDER BY lower(s.name), s.id
            """
        )
        return [dict(row) for row in cur.fetchall()]


def _society_name(name: str | None) -> str:
    text = clean_text(name, maximum=SOCIETY_MAX, what="Название общества")
    if len(text) < 2:
        raise InvalidProfile("Название общества: не короче 2 знаков")
    return text


def create_society(name: str, *, created_by: int) -> dict[str, Any]:
    text = _society_name(name)
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        try:
            cur.execute("INSERT INTO societies (name, created_by) VALUES (%s, %s) RETURNING id, name, created_at",
                        (text, created_by))
        except pg_errors.UniqueViolation:
            raise SocietyExists(f"Общество «{text}» уже есть в списке") from None
        row = cur.fetchone()
        conn.commit()
    return dict(row)


def rename_society(society_id: int, name: str) -> dict[str, Any] | None:
    text = _society_name(name)
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        try:
            cur.execute("UPDATE societies SET name = %s WHERE id = %s RETURNING id, name, created_at",
                        (text, society_id))
        except pg_errors.UniqueViolation:
            raise SocietyExists(f"Общество «{text}» уже есть в списке") from None
        row = cur.fetchone()
        conn.commit()
    return dict(row) if row else None


def delete_society(society_id: int) -> bool:
    """Убрать общество из списка; у учёток с ним общество становится пустым."""
    with connection.get_connection() as conn:
        deleted = conn.execute("DELETE FROM societies WHERE id = %s", (society_id,)).rowcount
        conn.commit()
    return bool(deleted)

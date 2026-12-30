"""Записи мероприятий раздела «Конференции» в базе. Проверка полей: industry_events.clean."""

from __future__ import annotations

from datetime import date
from typing import Any

from psycopg import errors as pg_errors
from psycopg.rows import dict_row

from oiltech_digest import industry_events
from oiltech_digest.db import connection

_COLUMNS = ("name", "short_name", "series", "starts_on", "ends_on", "month", "city", "country", "venue", "organizer",
            "theme", "site_url", "register_url", "note", "checked_on", "variants")
# Сначала с точной датой, в своём месяце позже них те, у кого известен только месяц, последними без даты.
_BY_DATE = "COALESCE(to_char(e.starts_on, 'YYYY-MM-DD'), e.month || '-99', '9999'), e.name, e.id"


class EventExists(ValueError):
    """Мероприятие с таким названием уже в списке."""


def events(user_id: int) -> list[dict[str, Any]]:
    """Все записи по дате начала; planned: отметил ли их этот человек."""
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(
            f"""
            SELECT e.*, p.user_id IS NOT NULL AS planned
            FROM industry_events e
            LEFT JOIN industry_event_plans p ON p.event_id = e.id AND p.user_id = %s
            ORDER BY {_BY_DATE}
            """,
            (user_id,),
        )
        return [dict(row) for row in cur.fetchall()]


def event(event_id: int) -> dict[str, Any] | None:
    with connection.get_connection() as conn:
        row = conn.cursor(row_factory=dict_row).execute(
            "SELECT * FROM industry_events WHERE id = %s", (event_id,)).fetchone()
    return dict(row) if row else None


def known() -> list[dict[str, Any]]:
    """Название, серия и даты всех записей: по ним загрузка файлом узнаёт мероприятие, которое уже в списке."""
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        return [dict(row) for row in cur.execute("SELECT name, series, starts_on, ends_on, month FROM industry_events").fetchall()]


def to_link(day: date, *, repeat_hours: int, window_days: int) -> list[dict[str, Any]]:
    """Начавшиеся мероприятия, у которых связь с публикациями не посчитана или считалась давно, пока не вышло окно дат."""
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(
            """
            SELECT e.* FROM industry_events e,
              LATERAL (SELECT COALESCE(e.starts_on, to_date(e.month, 'YYYY-MM')) AS first,
                              COALESCE(e.ends_on, (to_date(e.month, 'YYYY-MM') + interval '1 month')::date - 1) AS last) d
            WHERE d.first <= %s
              AND (e.linked_at IS NULL OR (e.linked_at < now() - make_interval(hours => %s) AND d.last + %s >= %s))
            ORDER BY d.first, e.id
            """,
            (day, repeat_hours, window_days, day),
        )
        return [dict(row) for row in cur.fetchall()]


def save(values: dict[str, Any], *, by: int | None, event_id: int | None = None) -> int | None:
    """Новая запись или правка event_id (нет такой: None). Связь с публикациями после правки считается заново."""
    row = {**values, "name_key": industry_events.name_key(values["name"])}
    with connection.get_connection() as conn:
        row["series"] = _known_series(conn, values["series"], event_id)
        try:
            if event_id is None:
                columns = (*_COLUMNS, "name_key", "created_by", "updated_by")
                found = conn.execute(
                    f"INSERT INTO industry_events ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})"
                    " RETURNING id",
                    [*(row[column] for column in columns[:-2]), by, by],
                ).fetchone()
            else:
                columns = (*_COLUMNS, "name_key")
                found = conn.execute(
                    f"UPDATE industry_events SET {', '.join(f'{column} = %s' for column in columns)}, updated_by = %s,"
                    " updated_at = now(), linked_at = NULL WHERE id = %s RETURNING id",
                    [*(row[column] for column in columns), by, event_id],
                ).fetchone()
        except pg_errors.UniqueViolation:
            raise EventExists(f"Мероприятие «{values['name']}» уже есть в списке") from None
        conn.commit()
    return int(found[0]) if found else None


def delete(event_id: int) -> bool:
    with connection.get_connection() as conn:
        deleted = conn.execute("DELETE FROM industry_events WHERE id = %s", (event_id,)).rowcount
        conn.commit()
    return bool(deleted)


def _known_series(conn, series: str, event_id: int | None) -> str:
    """Серия в том написании, в котором она уже есть у других записей: иначе «adipec» и «ADIPEC» были бы разными."""
    key = industry_events.name_key(series)
    rows = conn.execute("SELECT DISTINCT series FROM industry_events WHERE id IS DISTINCT FROM %s", (event_id,)).fetchall()
    return next((row[0] for row in rows if industry_events.name_key(row[0]) == key), series)


def mark(user_id: int, event_id: int) -> None:
    """«Я собираюсь»: отметка этого человека, повтор ничего не меняет."""
    with connection.get_connection() as conn:
        conn.execute("INSERT INTO industry_event_plans (user_id, event_id) SELECT %s, id FROM industry_events WHERE id = %s"
                     " ON CONFLICT DO NOTHING", (user_id, event_id))
        conn.commit()


def unmark(user_id: int, event_id: int) -> None:
    with connection.get_connection() as conn:
        conn.execute("DELETE FROM industry_event_plans WHERE user_id = %s AND event_id = %s", (user_id, event_id))
        conn.commit()

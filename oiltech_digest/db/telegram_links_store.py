"""Связка номера Telegram с учёткой (один к одному в обе стороны), сессии кабинета и попытки входа по подписи.

Связка заводится только с действующей подписью Telegram и верным паролем учётки (cabinet_auth). При связке материалы,
которые этот номер Telegram прислал боту раньше, переходят к учётке (colleague_materials.user_id); отвязка их не
отбирает. Отвязка закрывает сессии кабинета этой учётки, сессии сайта остаются."""

from __future__ import annotations

from typing import Any

from psycopg import errors as pg_errors
from psycopg.rows import dict_row

from oiltech_digest import cabinet_config
from oiltech_digest.db import connection


class LinkConflict(Exception):
    """Связка нарушила бы «один к одному»; текст для человека."""


TG_TAKEN = "Этот Telegram уже связан с другой учёткой. Отвяжите его там в «Моё → Настройки» или попросите администратора."
USER_TAKEN = ("Учётка уже связана с другим Telegram. Отвяжите прежний в «Моё → Настройки» на сайте или попросите "
              "администратора.")


def link_of_user(user_id: int) -> dict[str, Any] | None:
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute("SELECT user_id, tg_user_id, tg_username, linked_at FROM telegram_links WHERE user_id = %s",
                    (user_id,))
        row = cur.fetchone()
    return dict(row) if row else None


def user_of_telegram(tg_user_id: int) -> dict[str, Any] | None:
    """Учётка, связанная с номером Telegram, с полями входа и допуском; None: номер не связан."""
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(
            """
            SELECT u.id, u.email, u.role, u.created_at, u.display_name, u.society_id, u.theme, u.admitted_at
            FROM telegram_links l JOIN users u ON u.id = l.user_id
            WHERE l.tg_user_id = %s
            """,
            (tg_user_id,),
        )
        row = cur.fetchone()
    return dict(row) if row else None


def link(user_id: int, tg_user_id: int, tg_username: str | None) -> bool:
    """Связать. Та же пара уже связана: ничего не меняется, False. Номер или учётка заняты другой связкой:
    LinkConflict. Новая связка: True, и прежние материалы этого номера переходят к учётке."""
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute("SELECT user_id, tg_user_id FROM telegram_links WHERE user_id = %s OR tg_user_id = %s FOR UPDATE",
                    (user_id, tg_user_id))
        rows = cur.fetchall()
        for row in rows:
            if int(row["user_id"]) == user_id and int(row["tg_user_id"]) == tg_user_id:
                conn.rollback()
                return False
        for row in rows:
            if int(row["tg_user_id"]) == tg_user_id:
                raise LinkConflict(TG_TAKEN)
            raise LinkConflict(USER_TAKEN)
        try:
            cur.execute("INSERT INTO telegram_links (user_id, tg_user_id, tg_username) VALUES (%s, %s, %s)",
                        (user_id, tg_user_id, tg_username))
        except pg_errors.UniqueViolation:
            # Две связки одновременно: вторая видит занятое после первой.
            conn.rollback()
            raise LinkConflict(TG_TAKEN) from None
        cur.execute("UPDATE colleague_materials SET user_id = %s WHERE tg_user_id = %s AND user_id IS NULL",
                    (user_id, tg_user_id))
        conn.commit()
    return True


def unlink(user_id: int) -> bool:
    """Отвязать Telegram учётки и закрыть её сессии кабинета. Связки не было: False (сессии кабинета всё равно
    закрываются)."""
    with connection.get_connection() as conn:
        deleted = conn.execute("DELETE FROM telegram_links WHERE user_id = %s", (user_id,)).rowcount
        conn.execute("DELETE FROM user_sessions WHERE user_id = %s AND kind = 'cabinet'", (user_id,))
        conn.commit()
    return bool(deleted)


def close_cabinet_session(token: str) -> None:
    with connection.get_connection() as conn:
        conn.execute("DELETE FROM user_sessions WHERE session_token = %s AND kind = 'cabinet'", (token,))
        conn.commit()


def bind_material(material_id: int, tg_user_id: int | None) -> None:
    """Новый материал связанного номера Telegram сразу принадлежит его учётке."""
    if tg_user_id is None:
        return
    with connection.get_connection() as conn:
        conn.execute(
            "UPDATE colleague_materials SET user_id = (SELECT user_id FROM telegram_links WHERE tg_user_id = %s)"
            " WHERE id = %s AND user_id IS NULL",
            (tg_user_id, material_id),
        )
        conn.commit()


# --- попытки входа по подписи ------------------------------------------------------------------------------------------


def record_attempt(ip: str | None, tg_user_id: int | None, outcome: str) -> None:
    with connection.get_connection() as conn:
        conn.execute("INSERT INTO telegram_login_attempts (client_ip, tg_user_id, outcome) VALUES (%s, %s, %s)",
                     (ip, tg_user_id, outcome))
        conn.commit()


def failures_from(ip: str) -> tuple[int, float]:
    """Непринятых подписей с адреса за час и через сколько секунд освободится место. «Нужна связка» не неудача: подпись
    верная, человек ещё не связал Telegram."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT count(*), extract(epoch FROM min(created_at) + interval '1 hour' - now())"
            " FROM telegram_login_attempts WHERE client_ip = %s AND outcome = 'bad_signature'"
            " AND created_at > now() - interval '1 hour'",
            (ip,),
        ).fetchone()
    return int(row[0]), float(row[1] or 0)


def logins_of(tg_user_id: int) -> tuple[int, float]:
    """Входов по подписи номера Telegram за час и через сколько секунд освободится место."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT count(*), extract(epoch FROM min(created_at) + interval '1 hour' - now())"
            " FROM telegram_login_attempts WHERE tg_user_id = %s AND created_at > now() - interval '1 hour'",
            (tg_user_id,),
        ).fetchone()
    return int(row[0]), float(row[1] or 0)


def prune_attempts() -> int:
    with connection.get_connection() as conn:
        deleted = conn.execute(
            "DELETE FROM telegram_login_attempts WHERE created_at < now() - make_interval(days => %s)",
            (cabinet_config.TELEGRAM_LOGIN_ATTEMPTS_RETENTION_DAYS,),
        ).rowcount
        conn.commit()
    return int(deleted or 0)

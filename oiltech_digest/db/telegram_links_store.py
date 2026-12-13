"""Связка номера Telegram с учёткой (один к одному в обе стороны), коды связки, сессии кабинета и попытки входа.

Связку начинает вошедшая сессия платформы: она получает одноразовый код (issue_link_code), а связка заводится с
действующей подписью Telegram и этим кодом (cabinet_auth). Пароль в Telegram не вводится: ссылка с чужими данными
запуска не привяжет чужой Telegram к учётке. При связке материалы, которые этот номер Telegram прислал боту раньше,
переходят к учётке (colleague_materials.user_id); отвязка их не отбирает. Отвязка закрывает сессии кабинета этой
учётки, сессии сайта остаются."""

from __future__ import annotations

import hashlib
import re
import secrets
from typing import Any
import uuid

from psycopg import errors as pg_errors
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from oiltech_digest import cabinet_config
from oiltech_digest.db import connection


class LinkConflict(Exception):
    """Связка нарушила бы «один к одному»; текст для человека."""


TG_TAKEN = "Этот Telegram уже связан с другой учёткой. Отвяжите его там в разделе «Профиль» или попросите администратора."
USER_TAKEN = "Учётка уже связана с другим Telegram. Отвяжите прежний в разделе «Профиль» на сайте или попросите администратора."

# Код связки: 8 знаков без похожих (нет I, O, 0, 1), показывается как «ABCD-EFGH»; около 8·10¹¹ вариантов, неверных
# попыток с номера Telegram и с адреса ограниченное число в час.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8


def _code_hash(code: str) -> str:
    return hashlib.sha256(code.encode("ascii")).hexdigest()


def normalize_code(text: str | None) -> str | None:
    """Код из ввода человека или параметра запуска: без пробелов и дефисов, заглавными; не код: None."""
    value = re.sub(r"[\s-]", "", text or "").upper()
    return value if len(value) == CODE_LENGTH and all(ch in CODE_ALPHABET for ch in value) else None


def display_code(code: str) -> str:
    return f"{code[:4]}-{code[4:]}"


def issue_link_code(user_id: int) -> str:
    """Новый код связки учётке (прежний перестаёт действовать), срок TELEGRAM_LINK_CODE_SECONDS."""
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    with connection.get_connection() as conn:
        conn.execute(
            """
            INSERT INTO telegram_link_codes (user_id, code_hash, expires_at)
            VALUES (%s, %s, now() + make_interval(secs => %s))
            ON CONFLICT (user_id) DO UPDATE
              SET code_hash = EXCLUDED.code_hash, created_at = now(), expires_at = EXCLUDED.expires_at
            """,
            (user_id, _code_hash(code), cabinet_config.TELEGRAM_LINK_CODE_SECONDS),
        )
        conn.commit()
    return code


def take_link_code(code: str) -> int | None:
    """Погасить код: учётка, которая его выдала, если код действует; код одноразовый, и истёкший тоже удаляется."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "DELETE FROM telegram_link_codes WHERE code_hash = %s RETURNING user_id, expires_at > now()",
            (_code_hash(code),),
        ).fetchone()
        conn.commit()
    return int(row[0]) if row and row[1] else None


def owner_of_code(code: str) -> int | None:
    """Учётка, выдавшая действующий код, без траты кода (экран подтверждения связки); код не подходит: None."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT user_id FROM telegram_link_codes WHERE code_hash = %s AND expires_at > now()",
            (_code_hash(code),),
        ).fetchone()
    return int(row[0]) if row else None


def account_of(user_id: int) -> dict[str, Any]:
    """Почта и имя учётки для экрана подтверждения связки; учётки нет: пусто."""
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute("SELECT email, display_name FROM users WHERE id = %s", (user_id,))
        row = cur.fetchone()
    return dict(row) if row else {}


def unclaimed_materials(tg_user_id: int) -> int:
    """Сколько материалов этот номер прислал боту до связки: при связке они перейдут к учётке."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT count(*) FROM colleague_materials WHERE tg_user_id = %s AND user_id IS NULL", (tg_user_id,),
        ).fetchone()
    return int(row[0])


def code_failures_of(tg_user_id: int) -> tuple[int, float]:
    """Неверных кодов связки с номера Telegram за час и через сколько секунд освободится место."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT count(*), extract(epoch FROM min(created_at) + interval '1 hour' - now())"
            " FROM telegram_login_attempts WHERE tg_user_id = %s AND outcome = 'bad_code'"
            " AND created_at > now() - interval '1 hour'",
            (tg_user_id,),
        ).fetchone()
    return int(row[0]), float(row[1] or 0)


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
            SELECT u.id, u.email, u.role, u.created_at, u.display_name, u.society_id, u.theme, u.timezone,
                   u.admitted_at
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


# Сообщение очереди бота (bot_outbox): исключить номер из канала сигналов, связка снята. Живёт неделю.
CHANNEL_KICK = "channel_kick"
CHANNEL_KICK_DAYS = 7


def drop(conn, user_id: int) -> int | None:
    """Снять связку учётки в транзакции вызывающего. Канал сигналов только для связанных учёток, поэтому номер, который был
    связан, бот исключит из канала (задача в очереди бота; номер, связанный снова до её выдачи, не исключается). Связки
    не было: None, иначе номер Telegram."""
    row = conn.execute("DELETE FROM telegram_links WHERE user_id = %s RETURNING tg_user_id", (user_id,)).fetchone()
    if row is None:
        return None
    tg_user_id = int(row[0])
    conn.execute(
        # Выдать сразу, по каким бы часам очередь ни смотрела (у бота свои, у базы свои).
        "INSERT INTO bot_outbox (kind, dedupe_key, payload, not_before, expires_at)"
        " VALUES (%s, %s, %s, to_timestamp(0), now() + make_interval(days => %s))",
        (CHANNEL_KICK, f"{CHANNEL_KICK}:{tg_user_id}:{uuid.uuid4().hex}", Jsonb({"tg_user_id": tg_user_id}),
         CHANNEL_KICK_DAYS),
    )
    return tg_user_id


def unlink(user_id: int) -> bool:
    """Отвязать Telegram учётки и закрыть её сессии кабинета; номер уходит из канала сигналов. Связки не было: False
    (сессии кабинета всё равно закрываются)."""
    with connection.get_connection() as conn:
        dropped = drop(conn, user_id)
        conn.execute("DELETE FROM user_sessions WHERE user_id = %s AND kind = 'cabinet'", (user_id,))
        conn.commit()
    return dropped is not None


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
    """Неудач с адреса за час и через сколько секунд освободится место: несошедшаяся подпись и неверный код связки.
    Устаревшая подпись и пустые данные запуска не в счёт (это свои клиенты после долгой паузы, а не подбор); «нужна
    связка» тоже: подпись верная, человек ещё не связал Telegram."""
    with connection.get_connection() as conn:
        row = conn.execute(
            "SELECT count(*), extract(epoch FROM min(created_at) + interval '1 hour' - now())"
            " FROM telegram_login_attempts WHERE client_ip = %s AND outcome IN ('bad_signature', 'bad_code')"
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
    """Попытки входа старше срока хранения; заодно истёкшие коды связки (их и так не примут)."""
    with connection.get_connection() as conn:
        deleted = conn.execute(
            "DELETE FROM telegram_login_attempts WHERE created_at < now() - make_interval(days => %s)",
            (cabinet_config.TELEGRAM_LOGIN_ATTEMPTS_RETENTION_DAYS,),
        ).rowcount
        conn.execute("DELETE FROM telegram_link_codes WHERE expires_at < now()")
        conn.commit()
    return int(deleted or 0)

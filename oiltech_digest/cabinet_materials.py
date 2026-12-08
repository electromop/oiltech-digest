"""Материалы в кабинете: форма материала (те же поля и та же шкала из девяти оценок, что у бота, запись тем же путём)
и «Мои материалы» с путём «прислан, «Отбор», сигнал, выпуск».

Материал из кабинета: строка colleague_materials с origin = cabinet, учёткой автора и без сообщения Telegram; номер
Telegram ставится, если учётка связана. Сразу становится сигналом материала (material_signals.to_signal), «Отбор»
решает его, как материал из бота. Повтор отправки формы (двойное нажатие, обрыв связи) отдаёт прежний материал по
ключу формы. Файл: до TG_MATERIALS_MAX_FILE_BYTES, документ или картинка по началу файла, имя от человека в путь не
идёт (colleague_materials.store_file)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from oiltech_digest import colleague_materials as cm
from oiltech_digest import config, feed_window, material_signals
from oiltech_digest.db import connection, otbor_store, telegram_links_store
from oiltech_digest.db.repository import signal_digest_sql, signal_issue_month_sql
from oiltech_digest.otbor_pack_format import load_dictionaries

CLIENT_KEY = re.compile(r"[A-Za-z0-9-]{8,64}")
# Документы и картинки, как у бота: расширение и начало файла должны сходиться.
_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "pdf": (b"%PDF-",),
    "docx": (b"PK\x03\x04",), "xlsx": (b"PK\x03\x04",), "pptx": (b"PK\x03\x04",),
    "doc": (b"\xd0\xcf\x11\xe0",), "xls": (b"\xd0\xcf\x11\xe0",), "ppt": (b"\xd0\xcf\x11\xe0",),
    "png": (b"\x89PNG\r\n\x1a\n",), "jpg": (b"\xff\xd8\xff",), "jpeg": (b"\xff\xd8\xff",),
    "webp": (b"RIFF",),
}
FILE_TYPES_TEXT = "PDF, DOCX, XLSX, PPTX, DOC, XLS, PPT, PNG, JPG или WEBP"
SHOWCASES = {"business": "бизнес-лента", "technology": "технологический радар", "other": "раздел «Другое»"}


def check_file(name: str, data: bytes) -> None:
    """Файл формы: не пустой, не больше предела, документ или картинка (расширение и начало файла)."""
    if not data:
        raise cm.InvalidMaterial("Файл пустой")
    if len(data) > config.TG_MATERIALS_MAX_FILE_BYTES:
        raise cm.InvalidMaterial(f"Файл больше {config.TG_MATERIALS_MAX_FILE_BYTES // 1024 // 1024} МБ")
    suffix = Path(name or "").suffix.lower().lstrip(".")
    signatures = _SIGNATURES.get(suffix)
    if not signatures or not any(data.startswith(start) for start in signatures):
        raise cm.InvalidMaterial(f"Файл: {FILE_TYPES_TEXT}")
    if suffix == "webp" and data[8:12] != b"WEBP":
        raise cm.InvalidMaterial(f"Файл: {FILE_TYPES_TEXT}")


def check_form(material: dict[str, Any], *, has_file: bool) -> dict[str, Any]:
    """Поля формы кабинета теми же проверками, что у бота (colleague_materials)."""
    kind = str(material.get("kind") or "")
    if kind not in cm.KINDS:
        raise cm.InvalidMaterial("Неизвестный тип материала")
    if kind == "file" and not has_file:
        raise cm.InvalidMaterial("Приложите файл")
    if kind != "file" and has_file:
        raise cm.InvalidMaterial("Файл прикладывается только к материалу «файл»")
    companies = material.get("companies") or []
    if not isinstance(companies, list):
        raise cm.InvalidMaterial("Компании — списком")
    return {
        "kind": kind,
        "title": cm.check_title(str(material.get("title") or "")),
        "description": cm.check_description(str(material.get("description") or "")),
        "url": cm.check_url(str(material.get("url") or "")) if kind == "link" else None,
        "companies": cm.parse_companies(", ".join(str(item) for item in companies)),
        "verdict": cm.check_verdict(str(material.get("verdict") or "")),
        "verdict_comment": cm.check_comment(material.get("verdict_comment")),
    }


def submit(user: dict[str, Any], material: dict[str, Any], *, file: tuple[str, bytes] | None = None,
           client_key: str | None = None) -> tuple[dict[str, Any], bool]:
    """Записать материал из кабинета и завести его сигнал. Повтор с тем же ключом формы: прежний материал и False."""
    fields = check_form(material, has_file=file is not None)
    if client_key is not None and not CLIENT_KEY.fullmatch(client_key):
        raise cm.InvalidMaterial("Ключ формы неверный")
    file_fields: dict[str, Any] = {"file_name": None, "file_path": None, "file_size": None}
    if file is not None:
        check_file(file[0], file[1])
        path = cm.store_file(file[1], file[0])
        file_fields = {"file_name": (file[0] or "файл")[:300], "file_path": str(path), "file_size": len(file[1])}
    user_id = int(user["id"])
    link = telegram_links_store.link_of_user(user_id) or {}
    author = " ".join(str(user.get("display_name") or "").split()) or str(user["email"])
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(
            """
            INSERT INTO colleague_materials (
              kind, title, description, url, companies_json, verdict, verdict_comment, file_name, file_path, file_size,
              tg_user_id, tg_username, tg_author, user_id, origin, client_key)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'cabinet', %s)
            ON CONFLICT (user_id, client_key) WHERE client_key IS NOT NULL DO NOTHING
            RETURNING *
            """,
            (fields["kind"], fields["title"], fields["description"], fields["url"], Jsonb(fields["companies"]),
             fields["verdict"], fields["verdict_comment"], file_fields["file_name"], file_fields["file_path"],
             file_fields["file_size"], link.get("tg_user_id"), link.get("tg_username"), author[:200], user_id,
             client_key),
        )
        row = cur.fetchone()
        created = row is not None
        if row is None:
            cur.execute("SELECT * FROM colleague_materials WHERE user_id = %s AND client_key = %s",
                        (user_id, client_key))
            row = cur.fetchone()
        conn.commit()
    row = dict(row)
    if created:
        row["signal_id"] = material_signals.to_signal(row)
    return row, created


# --- «Мои материалы»: путь и итог ---------------------------------------------------------------------------------


def materials(user_id: int | None, *, limit: int = 50, offset: int = 0) -> tuple[list[dict[str, Any]], int]:
    """Материалы учётки (свои из кабинета и связанного номера из бота) или все (user_id None: администратор), новые
    первыми, с путём; и сколько их всего."""
    where, params = ("WHERE m.user_id = %(user)s", {"user": user_id}) if user_id is not None else ("", {})
    month = signal_issue_month_sql("s")
    with connection.get_connection() as conn:
        cur = conn.cursor(row_factory=dict_row)
        cur.execute(
            f"""
            WITH counted AS ({otbor_store.SIGNAL_TRIES_SQL})
            SELECT m.*, s.otbor_decision, s.signal_category, s.reject_reason, s.human_removal IS NOT NULL AS removed,
                   s.archived_at IS NOT NULL AS archived, {material_signals._OUTCOME_SQL} AS outcome,
                   CASE WHEN s.id IS NULL THEN FALSE ELSE {signal_digest_sql('s')} END AS in_digest,
                   CASE WHEN s.id IS NULL THEN NULL ELSE {month} END AS digest_month
            FROM colleague_materials m
            LEFT JOIN signals s ON s.id = m.signal_id
            LEFT JOIN counted t ON t.id = s.id
            {where}
            ORDER BY m.created_at DESC, m.id DESC
            LIMIT %(limit)s OFFSET %(offset)s
            """,
            {**params, "attempts": int(config.OTBOR_ATTEMPTS), "days": int(config.OTBOR_NEW_DAYS),
             "limit": max(1, min(int(limit), 200)), "offset": max(0, int(offset))},
        )
        rows = [dict(row) for row in cur.fetchall()]
        total = int(conn.execute(f"SELECT count(*) FROM colleague_materials m {where}", params).fetchone()[0])
    reasons = {value["code"]: value["label"] for value in load_dictionaries()["reject_reason"]["values"]}
    window = feed_window.current()
    return [{**cm.brief(row), "origin": row.get("origin") or "bot", "path": path(row, reasons, window)}
            for row in rows], total


def path(row: dict[str, Any], reasons: dict[str, str], window) -> list[dict[str, Any]]:
    """Путь материала по шагам: прислан, «Отбор», сигнал, выпуск. Шаг: что с ним (done, waiting, stopped) и словами."""
    steps = [{"step": "sent", "state": "done", "label": "Прислан",
              "at": row["created_at"].isoformat() if row.get("created_at") else None}]
    outcome = str(row.get("outcome") or "")
    kind = outcome.split(":", 1)[0]
    if not row.get("signal_id"):
        steps.append({"step": "otbor", "state": "waiting", "label": "«Отбор» ещё не смотрел"})
        return steps
    if row.get("removed"):
        steps.append({"step": "otbor", "state": "stopped", "label": "Убран людьми"})
        return steps
    if row.get("archived"):
        steps.append({"step": "otbor", "state": "stopped", "label": "Материал снят с платформы"})
        return steps
    if kind == "reject":
        reason = reasons.get(row.get("reject_reason") or "", "причина не указана")
        steps.append({"step": "otbor", "state": "stopped", "label": f"«Отбор» не взял: {reason}"})
        return steps
    if kind == "failed":
        steps.append({"step": "otbor", "state": "stopped", "label": "«Отбор» не ответил, материал сохранён"})
        return steps
    if kind != "accept":
        steps.append({"step": "otbor", "state": "waiting", "label": "Ждёт решения «Отбора»"})
        return steps
    showcase = SHOWCASES.get(row.get("signal_category") or "", "витрина не определена")
    steps.append({"step": "otbor", "state": "done", "label": f"«Отбор» взял: {showcase}"})
    steps.append({"step": "signal", "state": "done", "label": f"Сигнал №{row['signal_id']}",
                  "signal_id": row["signal_id"]})
    month = row.get("digest_month")
    if row.get("in_digest") and month:
        closed = not window.is_open(month)
        steps.append({"step": "issue", "state": "done" if closed else "waiting", "month": month,
                      "label": f"Вошёл в выпуск {month}" if closed else f"Отмечен «в дайджест», выпуск {month}"})
    else:
        steps.append({"step": "issue", "state": "waiting", "label": "В выпуск пока не отмечен"})
    return steps

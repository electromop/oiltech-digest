"""Одноразовые ссылки скачивания на 5 минут: выпуски закрытых месяцев, файлы разделов «Материалы» и «Конференции».

Мини-приложение Telegram скачивает файл системным окном (downloadFile): Telegram идёт по ссылке сам, без заголовка
входа, поэтому ссылка сама пропуск. Она случайная (256 бит, в базе только её SHA-256), одна учётка, один файл, один раз,
DOWNLOAD_LINK_SECONDS секунд. Запрос со входом другой учётки получает 403 и ссылку не тратит. Ответ: вложение с именем
файла и разрешением для веб-версии Telegram (Access-Control-Allow-Origin: https://web.telegram.org). Ссылка тратится до
сборки файла; сборка не удалась: ссылка снова годна до своего срока. Допуск учётки снят: её ссылки файл не отдают."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from oiltech_digest import cabinet_config, colleague_materials, feed_window, industry_event_files
from oiltech_digest.db import connection, repository
from oiltech_digest.documents import files as document_files

ISSUE_PDF = "issue_pdf"
# Файлы раздела «Конференции»: ref как в адресе (industry_event_files): my.ics, my.xlsx, «12.ics».
INDUSTRY_EVENTS = "industry_events"
# Файлы раздела «Материалы»: ref это номер материала или документа.
MATERIAL_FILE = "material_file"
DOCUMENT_FILE = "document_file"
# Выпуск целиком, как его выгружает архив на экране «Дайджест»: без фильтров экрана.
ISSUE_LIMIT = 500
TELEGRAM_WEB = "https://web.telegram.org"
_ADMITTED = "EXISTS (SELECT 1 FROM users u WHERE u.id = download_links.user_id AND u.admitted_at IS NOT NULL)"


class NotFound(Exception):
    """Файла нет или он не этого человека."""


class TooMany(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__("слишком много ссылок")
        self.retry_after = retry_after


class Refused(Exception):
    """Ссылка не годится: status 403 (чужая), 404 (нет такой), 410 (истекла или уже отдана)."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


@dataclass(frozen=True)
class File:
    content: bytes
    name: str
    media_type: str


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def closed_issues() -> list[dict[str, Any]]:
    """Выпуски закрытых месяцев, новые первыми: месяц, подпись и сколько материалов."""
    window = feed_window.current()
    return [{"month": row["month"], "label": feed_window.month_label(feed_window.parse_month(row["month"])),
             "materials": int(row["digest"])}
            for row in repository.feed_archive_months(window) if int(row.get("digest") or 0) > 0]


def _issue_name(month: str) -> str:
    return f"oiltech-digest-{month}.pdf"


def _stored(kind: str, ref: str, user_id: int) -> tuple[Path, str]:
    """Файл с диска и его имя: материал автору и администратору, документ только загрузившему."""
    number = int(ref) if ref.isascii() and ref.isdigit() and len(ref) <= 12 else 0
    found = None
    if kind == MATERIAL_FILE:
        found = colleague_materials.stored_file(number, user_id)
    elif kind == DOCUMENT_FILE:
        found = document_files.stored_file(number, user_id)
    if found is None:
        raise NotFound(f"{kind}:{ref}")
    return found


def _name(kind: str, ref: str, user_id: int) -> str:
    """Имя файла, который есть и открыт этому человеку (выпуск закрытого месяца открыт всем допущенным)."""
    if kind == ISSUE_PDF:
        if any(issue["month"] == ref for issue in closed_issues()):
            return _issue_name(ref)
        raise NotFound(f"{kind}:{ref}")
    if kind == INDUSTRY_EVENTS:
        return build(kind, ref, user_id).name
    return _stored(kind, ref, user_id)[1]


def create(user: dict[str, Any], kind: str, ref: str) -> dict[str, Any]:
    """Ссылка на файл для этой учётки. Файла нет: NotFound; ссылок за час больше предела: TooMany."""
    name = _name(kind, ref, int(user["id"]))
    token = secrets.token_urlsafe(32)
    with connection.get_connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", (21102, int(user["id"]) % 2_000_000_000))
        row = conn.execute(
            "SELECT count(*), extract(epoch FROM min(created_at) + interval '1 hour' - now()) FROM download_links"
            " WHERE user_id = %s AND created_at > now() - interval '1 hour'",
            (int(user["id"]),),
        ).fetchone()
        if int(row[0]) >= cabinet_config.DOWNLOAD_LINKS_PER_HOUR:
            raise TooMany(max(1, int(float(row[1] or 60))))
        conn.execute(
            "INSERT INTO download_links (token_hash, user_id, kind, ref, expires_at)"
            " VALUES (%s, %s, %s, %s, now() + make_interval(secs => %s))",
            (_hash(token), int(user["id"]), kind, ref, cabinet_config.DOWNLOAD_LINK_SECONDS),
        )
        conn.commit()
    return {"url": f"/api/downloads/{token}", "file_name": name,
            "expires_in": cabinet_config.DOWNLOAD_LINK_SECONDS}


def claim(token: str, viewer_id: int | None) -> tuple[int, str, str]:
    """Потратить ссылку: (учётка, вид, ссылка на файл). Чужая, истекшая, отданная, неизвестная или учётки без допуска:
    Refused, и чужой запрос ссылку не тратит."""
    digest = _hash(token)
    with connection.get_connection() as conn:
        row = conn.execute(
            "UPDATE download_links SET used_at = now() WHERE token_hash = %s AND used_at IS NULL AND expires_at > now()"
            f" AND (%s::bigint IS NULL OR user_id = %s) AND {_ADMITTED} RETURNING user_id, kind, ref",
            (digest, viewer_id, viewer_id),
        ).fetchone()
        if row is None:
            found = conn.execute(f"SELECT used_at IS NOT NULL OR expires_at <= now(), {_ADMITTED} FROM download_links"
                                 " WHERE token_hash = %s", (digest,)).fetchone()
        conn.commit()
    if row is not None:
        return int(row[0]), str(row[1]), str(row[2])
    if found is None:
        raise Refused(404, "Ссылки нет")
    if found[0]:
        raise Refused(410, "Ссылка уже использована или истекла: запросите файл заново")
    if not found[1]:
        raise Refused(403, "Доступ этой учётки закрыт")
    raise Refused(403, "Ссылка выдана другому человеку")


def release(token: str) -> None:
    """Файл не собрался: ссылка снова годна до своего срока."""
    with connection.get_connection() as conn:
        conn.execute("UPDATE download_links SET used_at = NULL WHERE token_hash = %s", (_hash(token),))
        conn.commit()


def build(kind: str, ref: str, user_id: int) -> File:
    """Собрать файл владельца ссылки. Выпуск закрытого месяца: тот же PDF, что на экране «Дайджест»; сборщик занят или
    нет Chromium: RuntimeError с текстом для человека."""
    if kind == INDUSTRY_EVENTS:
        try:
            file = industry_event_files.build(ref, user_id)
        except (industry_event_files.NoFile, industry_event_files.NothingToSave):
            raise NotFound(f"{kind}:{ref}") from None
        return File(file.content, file.name, file.media_type)
    if kind == ISSUE_PDF:
        from oiltech_digest.processing.digest import build_digest_content, render_digest_preview_pdf

        content = build_digest_content(month=ref, limit=ISSUE_LIMIT, min_score=0, max_score=100)
        return File(render_digest_preview_pdf(content), _issue_name(ref), "application/pdf")
    path, name = _stored(kind, ref, user_id)
    return File(path.read_bytes(), name, colleague_materials.download_type(path))


def prune() -> int:
    """Ссылки старше суток: срок им давно вышел."""
    with connection.get_connection() as conn:
        deleted = conn.execute("DELETE FROM download_links WHERE expires_at < now() - interval '1 day'").rowcount
        conn.commit()
    return int(deleted or 0)

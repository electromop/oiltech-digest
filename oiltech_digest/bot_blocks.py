"""Личный блок человека по кнопкам сводки недели в группе («Мне на оценку», «Мои материалы»): бот показывает его личным
сообщением только нажавшему. Данные только его собственные и открытые поля карточек; почты и текстов обратной связи
нет.

«Мне на оценку»: сколько карточек обеих витрин текущего месяца (по Москве) он ещё не оценил, тот же фильтр «Не оценено
мной», что в кабинете, и три из них с наибольшим баллом. «Мои материалы»: последние материалы его учётки (из бота и из
кабинета) и где каждый сейчас на своём пути."""

from __future__ import annotations

from typing import Any

from oiltech_digest import cabinet_materials, feed_window, signal_channel
from oiltech_digest.db import connection, repository

UNRATED, MATERIALS = "unrated", "materials"
TOP, MATERIALS_SHOWN = 3, 5


def unrated(user_id: int) -> dict[str, Any]:
    month = feed_window.month_key(feed_window._now().astimezone(feed_window.MSK).date().replace(day=1))
    total, candidates = 0, []
    with connection.get_connection() as conn:
        for showcase in ("business", "technology"):
            clauses, params = repository._radar_filters(showcase=showcase, month=month, unrated_by=int(user_id))
            where = " AND ".join(clauses)
            total += int(conn.execute(f"SELECT count(*) FROM signals s WHERE {where}", params).fetchone()[0])
            candidates += conn.execute(f"SELECT s.id, s.score FROM signals s WHERE {where}"
                                       " ORDER BY s.score DESC, s.id DESC LIMIT %s", [*params, TOP]).fetchall()
        top = [int(row[0]) for row in sorted(candidates, key=lambda row: (-float(row[1] or 0), -int(row[0])))[:TOP]]
        fields = signal_channel.open_fields(conn, top)
    keys = ("id", "title", "theme_code", "score", "band", "step")
    return {"kind": UNRATED, "month": month, "month_label": feed_window.month_label(feed_window.parse_month(month)),
            "total": total, "cards": [{key: fields[one][key] for key in keys} for one in top if one in fields]}


def materials(user_id: int) -> dict[str, Any]:
    rows, total = cabinet_materials.materials(int(user_id), limit=MATERIALS_SHOWN)
    return {"kind": MATERIALS, "total": total,
            "materials": [{"id": row["id"], "title": row["title"], "created_at": row["created_at"],
                           "status": row["path"][-1]["label"], "state": row["path"][-1]["state"]} for row in rows]}

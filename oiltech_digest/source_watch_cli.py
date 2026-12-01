"""Команда сторожа вёрстки источников (source_watch.py). Подключает её cli.build_parser (add_commands).

source-watch              шаг планировщика: раз в сутки с SOURCE_WATCH_HOUR по Москве проверка каждого включённого
                          источника тем путём, которым он собирается, и порог молчания по его истории; итог в базу,
                          смена вердикта (две проверки подряд): строка ТРЕВОГА и сообщение админам (флаг
                          SOURCE_WATCH_NOTIFY_ENABLED); --now: сейчас; --source-id: только эти источники;
                          --dry-run: проверка без записи и без сообщений; --rebaseline с --source-id: паспорт
                          источника заново (контрольные статьи и каркас), когда сайт сменился нарочно, а разбор верен
"""

from __future__ import annotations

import argparse
from collections import Counter


def cmd_source_watch(args: argparse.Namespace) -> None:
    from oiltech_digest import source_watch

    ids = [int(part) for part in str(args.source_id or "").replace(" ", "").split(",") if part]
    if args.rebaseline:
        if not ids or args.dry_run:
            raise SystemExit("source-watch --rebaseline: нужны номера источников (--source-id) "
                             "и запись (без --dry-run)")
        from oiltech_digest.db import connection, source_watch_store

        with connection.get_connection() as conn:
            dropped = source_watch_store.reset_passports(conn, ids)
            conn.commit()
        print(f"source-watch: паспортов сброшено {dropped}; контрольные статьи и каркас снимутся этой проверкой")
    result = source_watch.run(force=bool(args.now or ids or args.dry_run), source_ids=ids or None,
                              dry_run=args.dry_run)
    if result is None:
        print("source-watch: сегодня проверка уже была или ещё рано (с SOURCE_WATCH_HOUR по Москве); --now: сейчас")
        return
    counts = Counter(check["verdict"] for check in result.checks)
    summary = ", ".join(f"{source_watch.LABELS[v]} {counts[v]}" for v in source_watch.VERDICTS if counts[v])
    print(f"source-watch: источников {len(result.checks)}: {summary}"
          + (" (без записи)" if args.dry_run else f"; смен вердикта {len(result.changes)}"
             + (", сообщение админам поставлено" if result.job else "")))
    for check in result.checks:
        if check["verdict"] != source_watch.OK or args.verbose_all:
            print(f"    #{check['source_id']} {check['name']} [{check['path']}]: "
                  f"{source_watch.describe(check['verdict'], check['reason'])}")


def add_commands(sub) -> None:
    p_watch = sub.add_parser(
        "source-watch",
        help="сторож вёрстки источников: раз в сутки лента каждого источника тем путём, которым он собирается, и "
             "молчание дольше обычного (без ИИ и без записи статей)",
    )
    p_watch.add_argument("--now", action="store_true", help="проверить сейчас, не дожидаясь часа и суток")
    p_watch.add_argument("--source-id", default="", help="только эти источники: номера через запятую")
    p_watch.add_argument("--dry-run", action="store_true", help="проверить без записи в базу и без сообщений")
    p_watch.add_argument("--all", dest="verbose_all", action="store_true", help="печатать и работающие источники")
    p_watch.add_argument("--rebaseline", action="store_true",
                         help="с --source-id: снять паспорт заново (контрольные статьи и каркас), когда сайт сменился "
                              "нарочно, а разбор верен")
    p_watch.set_defaults(func=cmd_source_watch)

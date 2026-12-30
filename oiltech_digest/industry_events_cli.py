"""Команды раздела «Конференции». Подключает их cli.build_parser (add_commands).

link-industry-events     шаг планировщика: найти публикации о прошедших и идущих мероприятиях, раз в сутки на мероприятие
import-industry-events   добавить мероприятия файлом: список записей с полями формы; без --apply только проверка
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any


def cmd_link_industry_events(args: argparse.Namespace) -> None:
    from oiltech_digest import industry_event_linker

    done, failed = industry_event_linker.step()
    if not done and not failed:
        print("link-industry-events: нет мероприятий, которым пора искать публикации")
    for name, publications in done:
        print(f"link-industry-events: {name}, публикаций {publications if publications is not None else 'не посчитано'}")
    if failed:
        raise SystemExit(f"link-industry-events: поиск упал, повторит следующий цикл: {', '.join(failed)}")


def cmd_import_industry_events(args: argparse.Namespace) -> None:
    """Файл проверяется целиком до первой записи. Мероприятие уже в списке, под тем же названием или в той же серии с теми
    же датами: остаётся как есть, его мог поправить администратор. Удалённое им файл вернул бы, поэтому новые названы."""
    from oiltech_digest import industry_event_linker, industry_events
    from oiltech_digest.db import industry_event_store as store

    text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    checked = []
    for item in json.loads(text):
        try:
            values = industry_events.clean(item, day=industry_events.today())
        except industry_events.InvalidEvent as exc:
            raise SystemExit(f"import-industry-events: «{item.get('name')}» не принято. {exc}") from None
        if any(_same(values, other) for other in checked):
            raise SystemExit(f"import-industry-events: «{values['name']}» в файле дважды")
        checked.append(values)
    known = store.known()
    fresh = [values for values in checked if not any(_same(values, event) for event in known)]
    print(f"import-industry-events: в файле {len(checked)}, новых {len(fresh)}, уже в списке {len(checked) - len(fresh)}")
    for values in fresh:
        print(f"    новое: {values['name']}")
    if not args.apply:
        print("ничего не записано, запись с --apply")
        return
    for values in fresh:
        store.save(values, by=None)
    print(f"записано {len(fresh)}")
    done, failed = industry_event_linker.step()
    for name, publications in done:
        print(f"    {name}, публикаций {publications}")
    if failed:
        print(f"    поиск публикаций упал, повторит планировщик: {', '.join(failed)}")


def _same(one: dict[str, Any], other: dict[str, Any]) -> bool:
    """Одно и то же мероприятие: то же название или та же серия в те же дни."""
    from oiltech_digest.industry_events import days, name_key

    return name_key(one["name"]) == name_key(other["name"]) or (
        days(one) is not None and days(one) == days(other) and name_key(one["series"]) == name_key(other["series"]))


def add_commands(sub) -> None:
    p_link = sub.add_parser("link-industry-events",
                            help="шаг планировщика «Конференции»: публикации о прошедших и идущих мероприятиях (раз в сутки "
                                 "на мероприятие, без ИИ)")
    p_link.set_defaults(func=cmd_link_industry_events)

    p_import = sub.add_parser("import-industry-events", help="добавить мероприятия раздела «Конференции» файлом JSON (поля формы)")
    p_import.add_argument("--file", required=True, help="файл со списком записей; «-»: стандартный ввод")
    p_import.add_argument("--apply", action="store_true", help="записать; без флага только проверка и счёт")
    p_import.set_defaults(func=cmd_import_industry_events)

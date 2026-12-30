"""Команды раздела «Конференции». Подключает их cli.build_parser (add_commands).

link-industry-events   шаг планировщика: найти публикации о прошедших и идущих мероприятиях, раз в сутки на мероприятие
"""

from __future__ import annotations

import argparse


def cmd_link_industry_events(args: argparse.Namespace) -> None:
    from oiltech_digest import industry_event_linker

    done = industry_event_linker.step()
    if not done:
        print("link-industry-events: нет мероприятий, которым пора искать публикации")
    for name, publications in done:
        print(f"link-industry-events: {name}, публикаций {publications if publications is not None else 'не посчитано'}")


def add_commands(sub) -> None:
    p_link = sub.add_parser("link-industry-events",
                            help="шаг планировщика «Конференции»: публикации о прошедших и идущих мероприятиях (раз в сутки "
                                 "на мероприятие, без ИИ)")
    p_link.set_defaults(func=cmd_link_industry_events)

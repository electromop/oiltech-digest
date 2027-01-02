"""Команда колокольчика. Подключает её cli.build_parser (add_commands).

notifications   шаг планировщика: завести уведомления, которым пора, и обновить числа в напоминании о выпуске; печатает,
                сколько строк каждого вида завёл
"""

from __future__ import annotations

import argparse


def cmd_notifications(args: argparse.Namespace) -> None:
    from oiltech_digest import notifications

    created, failed = notifications.step()
    if not created and not failed:
        print("notifications: колокольчик не запущен (NOTIFICATIONS_SINCE)")
        return
    print("notifications: " + ", ".join(f"{label} {rows}" for label, rows in created.items()))
    if failed:
        raise SystemExit(f"notifications: не заведено, повторит следующий цикл: {', '.join(failed)}")


def add_commands(sub) -> None:
    p_step = sub.add_parser("notifications", help="шаг планировщика: завести уведомления колокольчика, которым пора (без ИИ "
                                                  "и без сообщений бота)")
    p_step.set_defaults(func=cmd_notifications)

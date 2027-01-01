"""Тексты интерфейса без длинных и средних тире: строки экранов, ответы сервера и сообщения бота. Комментарии, описания
функций и тесты не в счёт."""

from __future__ import annotations

import ast
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend/src"
# Модули, чьи строки читает человек: экран, бот, журнал, отказы и выгрузки. Промпты агентов живут отдельно и сюда не входят.
SPOKEN = ("agent_watch.py", "api.py", "admission.py", "auth.py", "auth_limits.py", "bot_api.py", "cabinet_api.py",
          "cabinet_materials.py", "colleague_materials.py", "company_parents.py", "consumer_reactions_journal.py",
          "documents/parsing.py", "downloads_api.py", "exchange_journal.py", "feedback_cards.py",
          "feedback_changes.py", "feedback_describe.py", "feedback_journal.py", "feedback_journal_api.py",
          "feedback_journal_applied.py", "feedback_journal_base.py", "feedback_marks.py", "feedback_rule_library.py",
          "feedback_rules.py", "feedback_slice.py", "feedback_undo.py", "feedback_waiting.py",
          "industry_event_files.py", "industry_events.py", "industry_events_api.py", "industry_events_cli.py", "lanes.py",
          "materials_api.py", "notifications.py", "notifications_base.py", "notifications_cli.py", "notifications_issue.py",
          "notifications_materials.py", "notifications_rules.py", "notifications_sources.py", "participant_edits.py",
          "participant_edits_journal.py", "rule_check_count.py", "rule_check_verdict.py", "signal_channel.py",
          "stats_export.py", "tg_channel.py", "tg_group.py", "tg_materials_bot.py", "tg_render.py")
_DASH = re.compile("[\u2013\u2014]")
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.S)
# «//» после двоеточия или кавычки это адрес в строке, а не комментарий.
_LINE_COMMENT = re.compile(r"(^|[^:\"'`])//.*$", re.M)


def _without_comments(source: str) -> str:
    """Исходник экрана без комментариев, с прежними номерами строк."""
    kept_lines = _BLOCK_COMMENT.sub(lambda found: "\n" * found.group().count("\n"), source)
    return _LINE_COMMENT.sub(r"\1", kept_lines)


def _screens() -> list[Path]:
    support = ("Fixtures", "TestSupport", "TestServer")
    return [path for path in sorted(SRC.rglob("*.ts*"))
            if ".test." not in path.name and not any(word in path.name for word in support)]


def test_screens_have_no_long_dashes():
    screens = _screens()
    assert len(screens) > 100
    found = [f"{path.relative_to(SRC)}:{number}: {line.strip()[:120]}" for path in screens
             for number, line in enumerate(_without_comments(path.read_text(encoding="utf-8")).splitlines(), start=1)
             if _DASH.search(line)]
    assert found == []


def _texts(path: Path) -> list[tuple[int, str]]:
    """Строки модуля, кроме описаний модулей, классов и функций."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    described = [node.body[0] for node in ast.walk(tree) if isinstance(
        node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body]
    descriptions = {id(first.value) for first in described if isinstance(first, ast.Expr)}
    return [(node.lineno, node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in descriptions]


def test_server_and_bot_messages_have_no_long_dashes():
    # Одиночное тире это не текст, а ответ человека «нет», который бот разбирает.
    found = [f"{name}:{line}: {text.strip()[:120]}" for name in SPOKEN for line, text in _texts(ROOT / "oiltech_digest" / name)
             if _DASH.search(text) and len(text.strip()) > 1]
    assert found == []

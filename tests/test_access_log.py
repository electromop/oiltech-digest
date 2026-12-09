"""Журнал доступа uvicorn: параметры запуска мини-приложения Telegram (в них код связки) в журнал не попадают."""

import logging

from oiltech_digest import logging_utils


def _access(path: str) -> logging.LogRecord:
    return logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                             ("203.0.113.5:50000", "GET", path, "1.1", 200), None)


def test_access_log_hides_telegram_launch_parameters_and_keeps_the_rest():
    record = _access("/?tgWebAppStartParam=link_ABCD2345&tgWebAppVersion=9.1&screen=mine")
    assert logging_utils.AccessQueryFilter().filter(record) is True
    line = record.getMessage()
    assert "ABCD2345" not in line and "9.1" not in line
    assert "screen=mine" in line and line.startswith("203.0.113.5:50000")


def test_ordinary_requests_are_logged_as_they_are():
    record = _access("/api/signals?month=2026-12")
    logging_utils.AccessQueryFilter().filter(record)
    assert "/api/signals?month=2026-12" in record.getMessage()


def test_logging_setup_puts_the_filter_on_the_access_log_once():
    logging_utils.setup_logging("api")
    logging_utils.setup_logging("api")
    access = logging.getLogger("uvicorn.access")
    assert sum(isinstance(item, logging_utils.AccessQueryFilter) for item in access.filters) == 1

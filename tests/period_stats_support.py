"""Помощники тестов «Статистики» за период."""

from oiltech_digest.db import analytics


def no_cbr_rate(monkeypatch, rate: float = 80.0) -> None:
    """Курс ЦБ подставлен: тест в сеть не ходит."""
    monkeypatch.setattr(analytics.fx, "usd_rub",
                        lambda on, today=None: {"rate": rate, "date": on.isoformat(), "source": "ЦБ РФ"})

"""Витрины по месяцу, шов 1, API на изолированной базе: выборка и сводка обеих витрин показывают один месяц, тот же, что
у выпуска. Месяц карточки по правилу выпуска: у сигнала ленты месяц его статьи по дате публикации (без неё по дате
сбора), у находки радара и материала месяц поступления по Москве. Без параметра текущий месяц по Москве, «all» все
месяцы. Сводка отдаёт список месяцев с открытым окном прошлого месяца, плашки по месяцу и темы месяца с числом и
средним баллом, включая «Без темы». Часы окна замораживаются подменой feed_window._now.
"""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import api, config, feed_window
from oiltech_digest.db import repository
from tests.signal_card_support import admin, feed_signal, radar_finding, user  # noqa: F401: фикстуры
from tests.digest_user_path_support import msk
from tests.otbor_support import colleague_material
from tests.otbor_support import contour  # noqa: F401: фикстура


@pytest.fixture(autouse=True)
def december(monkeypatch):
    """Сейчас 5 декабря 2026 по Москве; окно выпуска закрывает прошлый месяц 11-го: ноябрь открыт до 10-го."""
    monkeypatch.setattr(config, "FEED_ROLLOVER_DAY", 11)
    monkeypatch.setattr(feed_window, "_now", lambda: msk(2026, 12, 5, 12, 0))


def api_get(path, user, **params):
    """Запрос витрины как есть: без месяца сервер берёт текущий (общий помощник тестов подставил бы все месяцы)."""
    api.app.dependency_overrides[api.require_user] = lambda: user
    try:
        response = TestClient(api.app).get(path, params=params)
    finally:
        api.app.dependency_overrides.pop(api.require_user, None)
    assert response.status_code == 200, response.text
    return response.json()


def _arrived(signal_id, moment):
    with repository.get_connection() as conn:
        conn.execute("UPDATE signals SET first_seen_at = %s WHERE id = %s", (moment, signal_id))
        conn.commit()


def _finding(key, title, arrived, **fields):
    signal_id = radar_finding(key, title, f"Текст: {title}.", **fields)
    _arrived(signal_id, arrived)
    return signal_id


def _titles(user, showcase="technology", **params):
    return sorted(card["title"] for card in api_get("/api/signals", user, showcase=showcase, **params))


def test_radar_shows_one_month_by_arrival_in_moscow_and_all_months_on_request(user):
    _finding("nov", "Ноябрьская находка", msk(2026, 11, 20, 10, 0))
    # 1 декабря 00:15 по Москве это ещё 30 ноября по UTC: месяц поступления по Москве.
    _finding("dec", "Декабрьская находка", msk(2026, 12, 1, 0, 15))

    assert _titles(user) == ["Декабрьская находка"]
    assert _titles(user, month="2026-12") == ["Декабрьская находка"]
    assert _titles(user, month="2026-11") == ["Ноябрьская находка"]
    assert _titles(user, month="2026-10") == []
    assert _titles(user, month="all") == ["Декабрьская находка", "Ноябрьская находка"]


def test_feed_signal_lives_in_the_month_of_its_article_publication_or_collection(user):
    feed_signal("Опубликована в ноябре", "Текст.", published=datetime(2026, 11, 28, 9, tzinfo=timezone.utc),
                collected=datetime(2026, 12, 2, 9, tzinfo=timezone.utc))
    feed_signal("Без даты публикации", "Текст.", published=None,
                collected=datetime(2026, 12, 3, 9, tzinfo=timezone.utc))

    assert _titles(user, "business", month="2026-11") == ["Опубликована в ноябре"]
    assert _titles(user, "business") == ["Без даты публикации"]


def test_month_outside_the_pattern_is_refused(user):
    api.app.dependency_overrides[api.require_user] = lambda: user
    try:
        client = TestClient(api.app)
        for path in ("/api/signals", "/api/signals/summary"):
            for wrong in ("2026-13", "2026-1", "все", "ALL", "2026-11-01"):
                assert client.get(path, params={"month": wrong}).status_code == 422, (path, wrong)
    finally:
        api.app.dependency_overrides.pop(api.require_user, None)


def _summary(user, showcase="technology", **params):
    return api_get("/api/signals/summary", user, showcase=showcase, **params)


def test_summary_counts_tiles_of_the_month_and_lists_months_with_the_open_window(user):
    _finding("oct", "Октябрьская", msk(2026, 10, 15, 12, 0))
    _finding("nov", "Ноябрьская", msk(2026, 11, 29, 12, 0))
    _finding("dec-1", "Декабрьская первая", msk(2026, 12, 1, 9, 0))
    _finding("dec-3", "Декабрьская вторая", msk(2026, 12, 3, 9, 0))

    december = _summary(user)
    assert december["month"] == "2026-12"
    assert (december["total"], december["matching"]) == (2, 2)
    assert _summary(user, month="2026-11")["total"] == 1
    everything = _summary(user, month="all")
    assert (everything["month"], everything["total"]) == (None, 4)
    # С первого месяца с карточками до текущего, новые первыми; прошлый месяц открыт для отметок до 10-го.
    assert december["months"] == [
        {"month": "2026-12", "open": True, "open_until": None},
        {"month": "2026-11", "open": True, "open_until": "2026-12-10"},
        {"month": "2026-10", "open": False, "open_until": None},
    ]


def test_new_for_7_days_counts_inside_the_chosen_month(user):
    # «Новые за 7 дней» считает часы базы (они не заморожены): карточка, поступившая сейчас, новая в своём месяце и
    # не видна в другом.
    radar_finding("fresh", "Только что найдена", "Текст.")
    this_month = datetime.now(feed_window.MSK).strftime("%Y-%m")

    assert _summary(user, month=this_month)["new_7d"] == 1
    assert _summary(user, month="2026-10")["new_7d"] == 0


def test_previous_month_closes_on_the_rollover_day(user, monkeypatch):
    _finding("nov", "Ноябрьская", msk(2026, 11, 29, 12, 0))
    monkeypatch.setattr(feed_window, "_now", lambda: msk(2026, 12, 11, 0, 0))

    assert _summary(user)["months"] == [
        {"month": "2026-12", "open": True, "open_until": None},
        {"month": "2026-11", "open": False, "open_until": None},
    ]


def test_empty_showcase_still_offers_the_months_open_for_marks(user):
    summary = _summary(user, "business")
    assert (summary["total"], summary["themes"]) == (0, [])
    assert summary["months"] == [
        {"month": "2026-12", "open": True, "open_until": None},
        {"month": "2026-11", "open": True, "open_until": "2026-12-10"},
    ]


def test_months_list_only_months_with_cards_not_every_month_since_the_oldest(user):
    # Старая публикация (дата 2008 года) не растягивает список на сотни пустых месяцев.
    _finding("old", "Старая публикация", msk(2008, 9, 10, 12, 0))
    _finding("oct", "Октябрьская", msk(2026, 10, 15, 12, 0))
    _finding("dec", "Декабрьская", msk(2026, 12, 2, 9, 0))

    assert [item["month"] for item in _summary(user)["months"]] == ["2026-12", "2026-11", "2026-10", "2008-09"]
    assert _titles(user, month="2008-09") == ["Старая публикация"]


def test_summary_gives_every_theme_of_the_month_its_count_and_average_score(user):
    from tests.signal_card_support import DRILLING, tag

    tag(DRILLING)
    _finding("a", "Бурение сильное", msk(2026, 12, 2, 9, 0), score=80)
    _finding("b", "Бурение слабое", msk(2026, 12, 2, 10, 0), score=51)
    # Ранняя карточка с темой свободным текстом: в группе «Без темы».
    _finding("c", "Ранняя карточка", msk(2026, 12, 2, 11, 0), theme="Роботы на буровой", score=40)
    _finding("d", "Ноябрьское бурение", msk(2026, 11, 20, 9, 0), score=10)

    assert _summary(user)["themes"] == [
        {"theme": DRILLING, "count": 2, "avg_score": 66},
        {"theme": "Без темы", "count": 1, "avg_score": 40},
    ]
    # Темы считают текущую выборку, кроме самой темы: список «Тема» не сжимается до выбранной.
    assert _summary(user, q="слабое", theme=DRILLING)["themes"] == [{"theme": DRILLING, "count": 1, "avg_score": 51}]
    # Раскрытая группа берёт свои карточки фильтром темы, «Без темы» тоже.
    assert _titles(user, theme=DRILLING) == ["Бурение сильное", "Бурение слабое"]
    assert _titles(user, theme="Без темы") == ["Ранняя карточка"]
    assert _summary(user, theme="Без темы")["matching"] == 1


def test_rejected_tile_of_the_admin_counts_the_month(admin):
    for key, moment in (("nov", msk(2026, 11, 20, 9, 0)), ("dec", msk(2026, 12, 2, 9, 0))):
        signal_id = _finding(key, f"Убрана в архив {key}", moment)
        with repository.get_connection() as conn:
            conn.execute("UPDATE signals SET archived_at = now() WHERE id = %s", (signal_id,))
            conn.commit()

    assert _summary(admin)["rejected"] == 1
    assert _summary(admin, month="all")["rejected"] == 2
    assert [card["title"] for card in api_get("/api/signals", admin, section="all")] == ["Убрана в архив dec"]


def test_card_score_step_is_a_word_of_the_band_dictionary_for_old_scores_too(user):
    for key, score in (("high", 85), ("mid", 70), ("low", 45), ("weak", 20)):
        _finding(key, f"Балл {score}", msk(2026, 12, 2, 9, 0), score=score)
    banded = _finding("band", "Ступень второго вызова", msk(2026, 12, 2, 9, 0), score=50)
    with repository.get_connection() as conn:
        conn.execute("UPDATE signals SET score_band = 'strong' WHERE id = %s", (banded,))
        conn.commit()

    steps = {card["title"]: card["score_step"] for card in api_get("/api/signals", user)}
    assert steps == {"Балл 85": "сильный", "Балл 70": "полезный", "Балл 45": "наблюдать", "Балл 20": "слабый",
                     "Ступень второго вызова": "сильный"}


def test_colleague_material_lives_in_the_month_it_arrived_in_moscow(user, contour, monkeypatch):
    colleague_material(monkeypatch, "Материал о тендере")
    with repository.get_connection() as conn:
        # 30 ноября 21:30 UTC это уже 1 декабря по Москве.
        conn.execute("UPDATE signals SET first_seen_at = %s WHERE origin = 'material'",
                     (datetime(2026, 11, 30, 21, 30, tzinfo=timezone.utc),))
        conn.commit()

    assert _titles(user, "business") == ["Материал о тендере"]
    assert _titles(user, "business", month="2026-11") == []


def test_tiles_in_digest_and_with_feedback_count_the_chosen_month(user):
    nov = _finding("nov", "Ноябрьская", msk(2026, 11, 20, 9, 0))
    dec = _finding("dec", "Декабрьская", msk(2026, 12, 2, 9, 0))
    with repository.get_connection() as conn:
        for signal_id in (nov, dec):
            conn.execute("INSERT INTO signal_marks (signal_id, status) VALUES (%s, 'digest')", (signal_id,))
            conn.execute(
                "INSERT INTO signal_feedback_events (signal_id, event_type, verdict, comment)"
                " VALUES (%s, 'comment_added', 'approved', 'годится')",
                (signal_id,))
        conn.commit()

    for month, title in (("2026-12", "Декабрьская"), ("2026-11", "Ноябрьская")):
        summary = _summary(user, month=month)
        assert (summary["in_digest"], summary["with_feedback"]) == (1, 1)
        assert _titles(user, month=month, tile="in_digest") == [title]
    assert _summary(user, month="all")["in_digest"] == 2


def test_group_pages_on_the_server_by_theme_and_score(user):
    from tests.signal_card_support import DRILLING, tag

    tag(DRILLING)
    for index in range(5):
        _finding(f"d{index}", f"Бурение {index}", msk(2026, 12, 2, 9, 0), score=90 - index)
    _finding("other", "Ранняя", msk(2026, 12, 2, 9, 0), theme="Роботы", score=99)

    first = api_get("/api/signals", user, theme=DRILLING, limit=2, offset=0)
    second = api_get("/api/signals", user, theme=DRILLING, limit=2, offset=2)
    assert [card["title"] for card in first + second] == ["Бурение 0", "Бурение 1", "Бурение 2", "Бурение 3"]


def test_cli_signals_finds_a_theme_by_part_of_its_name_and_says_when_it_is_ambiguous(user, capsys):
    from oiltech_digest import cli
    from tests.signal_card_support import DRILLING, tag

    tag(DRILLING)
    tag("Добыча, механизированный фонд")
    _finding("a", "Бурение один", msk(2026, 12, 2, 9, 0))

    cli.main(["signals", "--theme", "бурение"])
    assert "Бурение один" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="подходит несколько тем"):
        cli.main(["signals", "--theme", "о"])
    with pytest.raises(SystemExit, match="нет темы"):
        cli.main(["signals", "--theme", "лунная"])


def test_months_with_cards_are_kept_in_memory_for_a_while_not_counted_on_every_filter(user, monkeypatch):
    # Запрос месяцев идёт по всем видимым карточкам и дорог; сводку зовут на каждую смену фильтров.
    _finding("oct", "Октябрьская", msk(2026, 10, 15, 12, 0))
    first = [item["month"] for item in _summary(user)["months"]]
    _finding("old", "Старая публикация", msk(2008, 9, 10, 12, 0))

    assert [item["month"] for item in _summary(user)["months"]] == first
    monkeypatch.setattr(repository, "SHOWCASE_MONTHS_TTL", 0)
    assert [item["month"] for item in _summary(user)["months"]] == first + ["2008-09"]


def test_rejected_count_is_counted_only_for_the_administrator(user, admin, monkeypatch):
    # Число «Отклонённых» дорогое (все разделы отклонённого) и участнику не отдаётся: для него его и не считают.
    counted = []
    real = repository.rejected_sections_count
    monkeypatch.setattr(repository, "rejected_sections_count", lambda *args: counted.append(1) or real(*args))
    _finding("dec", "Декабрьская", msk(2026, 12, 2, 9, 0))

    assert "rejected" not in _summary(user)
    assert counted == []
    assert _summary(admin)["rejected"] == 0
    assert counted == [1]

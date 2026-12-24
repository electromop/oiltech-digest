"""Повторы, которых не видно по заголовку: издания пересказывают одну новость с разными заголовками, а суть у карточек
почти одна. Пара идёт к судье по сходству сути, при общей компании достаточно меньшего. Находка радара сверяется с
лентой тем же судьёй и карточке ленты уступает."""

from datetime import datetime, timedelta, timezone

from psycopg.types.json import Json

from oiltech_digest.db import repository
from oiltech_digest.processing import external_ai, reprints
from tests.test_admission import _sql
from tests.test_signal_unified_store import _article, _process, _radar_card, user  # noqa: F401: фикстура

FIELD = ("Газовая компания ввела на Ямале Северное месторождение проектной мощностью 32 млрд кубометров газа в год."
         " Морскую часть разбуривают горизонтальными скважинами с берега, построено 70 скважин из 170.")
FIELD_RETOLD = ("Северное месторождение на Ямале запущено, запасы около 2 трлн кубометров газа. Горизонтальные скважины"
                " бурят с берега, построено 70, мощность 32 млрд кубометров в год.")
RIG = "Буровой подрядчик получил вторую автоматическую установку и начал бурение в бассейне Аппалачи."
TITLE, RETOLD = "Первый газ поступил в единую систему", "Компания запустила новый промысел за полярным кругом"


def _card(n, title, summary, *, source, companies=(), days_ago=0.0):
    """Карточка ленты с русским заголовком, сутью и участниками «Карточки»."""
    article = _article(n, title=f"{title} {source}", source=source,
                       collected=datetime.now(timezone.utc) - timedelta(days=days_ago))
    _process(article, title_ru=title, summary=summary)
    _sql("UPDATE signals SET participants_json = %s WHERE origin_article_id = %s",
         (Json([{"name": name} for name in companies]), article))
    return article


def _pairs(**band):
    return {(row["a_id"], row["b_id"]) for row in reprints.find_candidates(days=14, **band)}


def _signal(article):
    return _sql("SELECT id, merged_into_signal_id FROM signals WHERE origin_article_id = %s", (article,))[0]


def test_retelling_under_another_title_goes_to_the_judge(user):
    first = _card(201, TITLE, FIELD, source="EnergyLand")
    second = _card(202, RETOLD, FIELD_RETOLD, source="Агентство")
    _card(203, "Подрядчик расширяет парк установок", RIG, source="World Oil")

    assert _pairs() == {(first, second)}
    # Прицельная проверка полосы сходства заголовков смотрит только заголовки.
    assert _pairs(max_overlap=0.6) == set()


def test_weaker_likeness_is_enough_only_with_a_common_company(user):
    gist = "Нефтяная компания обновила стратегию: добыча вырастет на 2% в год, расходы сократят к 2030 году."
    other = ("Нефтяная компания пробурит до 30 разведочных скважин к 2029 году и сместит портфель в сторону ценных"
             " проектов.")
    first = _card(211, "Новая стратегия и прогноз", gist, source="Major", companies=("Major Oil plc",))
    second = _card(212, "До 30 разведочных скважин", other, source="Upstream", companies=("Major Oil",))
    _card(213, "Разведка до конца десятилетия", other, source="Reuters", companies=("Independent Energy",))

    pairs = _pairs()
    assert (first, second) in pairs
    assert not any(first in pair and second not in pair for pair in pairs)


def test_gist_rule_skips_one_publication_and_distant_dates(user):
    _card(221, TITLE, FIELD, source="EnergyLand")
    _card(222, RETOLD, FIELD_RETOLD, source="EnergyLand")
    assert _pairs() == set()

    _card(223, "Промысел введён в строй", FIELD_RETOLD, source="Агентство", days_ago=reprints.GIST_MAX_DAYS + 1)
    assert _pairs() == set()


def test_pair_found_by_gist_is_judged_once(user):
    first = _card(231, TITLE, FIELD, source="EnergyLand")
    second = _card(232, RETOLD, FIELD_RETOLD, source="Агентство")
    radar = _radar_card("gas", "Запуск Северного месторождения", summary=FIELD)
    issued = {(first, second), (-radar, first), (-radar, second)}
    assert _pairs() == issued

    _sql("INSERT INTO background_jobs (kind, status, payload_json, result_json)"
         " VALUES ('reprint_review', 'ok', %s, %s)",
         (Json({"pairs": [], "dry_run": False, "full_check": True}),
          Json({"verdicts": [{"a_id": a, "b_id": b, "same_event": False} for a, b in issued]})))
    assert _pairs() == set()


def test_radar_finding_is_checked_against_the_feed_but_not_against_another_finding(user):
    article = _card(241, TITLE, FIELD, source="EnergyLand")
    radar = _radar_card("gas", "Запуск Северного месторождения", summary=FIELD_RETOLD)
    _radar_card("rig", "Подрядчик расширяет парк установок", summary=RIG)
    _radar_card("rig-again", "Вторая автоматическая установка", summary=RIG)

    assert _pairs() == {(-radar, article)}

    payload = external_ai.build_reprint_review_payload({"pairs": [{"a_id": -radar, "b_id": article}]})
    [pair] = payload["pairs"]
    assert (pair["a"]["id"], pair["a"]["title"], pair["a"]["raw_text"]) == (
        -radar, "Запуск Северного месторождения", FIELD_RETOLD)
    assert (pair["b"]["id"], pair["b"]["raw_text"]) == (article, "текст")


def _apply(pairs, verdicts):
    job = repository.create_background_job(
        "reprint_review",
        {"pairs": [{"a_id": a, "b_id": b} for a, b in pairs], "dry_run": False, "full_check": True},
        queue_name="external-ai")
    return external_ai.apply_reprint_review_result({"verdicts": verdicts}, job_id=job["id"])


def _same(a, b, primary):
    return {"a_id": a, "b_id": b, "same_event": True, "primary_id": primary, "reason": "Один запуск",
            "a_len": 100, "b_len": 50}


def test_radar_copy_of_a_feed_event_gives_way_to_the_feed_card(user):
    """Судья выбрал главной находку радара: главной всё равно остаётся карточка ленты. Лента сама оказалась копией
    другой статьи: находка идёт к главной карточке группы."""
    main = _card(251, TITLE, FIELD, source="EnergyLand")
    copy = _card(252, RETOLD, FIELD_RETOLD, source="Агентство")
    radar = _radar_card("gas", "Запуск Северного месторождения", summary=FIELD)

    applied = _apply([(-radar, copy), (main, copy)], [_same(-radar, copy, -radar), _same(main, copy, main)])

    assert applied == {"applied": 2, "skipped": 0}
    root = _signal(main)
    assert root[1] is None
    assert _signal(copy)[1] == root[0]
    assert _sql("SELECT merged_into_signal_id, merge_reason FROM signals WHERE id = %s", (radar,)) == [
        (root[0], "Один запуск")]


def _band(ref, band, *, seen=None):
    """Ступень балла карточки: статья ленты или находка радара (номер со знаком минус)."""
    column = "origin_article_id" if ref > 0 else "-id"
    _sql(f"UPDATE signals SET score_band = %s, first_seen_at = COALESCE(%s, first_seen_at) WHERE {column} = %s",
         (band, seen, ref))


def _hidden():
    """Кто за кем спрятан: номер карточки и номер главной."""
    ref = "CASE WHEN {0}.origin = 'feed' THEN {0}.origin_article_id ELSE -{0}.id END"
    return dict(_sql(f"SELECT {ref.format('s')}, {ref.format('m')} FROM signals s"
                     " JOIN signals m ON m.id = s.merged_into_signal_id"))


def test_the_card_with_the_higher_step_stays_whichever_text_is_fuller(user):
    """Полная статья о том же событии оценена слабее: спрячь она сильную карточку, событие ушло бы из канала и списка
    сильных. Ступени равны: остаётся полная."""
    full = _card(281, TITLE, FIELD, source="EnergyLand")
    strong = _card(282, RETOLD, FIELD_RETOLD, source="Агентство")
    _band(full, "watch"), _band(strong, "strong")
    assert _apply([(full, strong)], [_same(full, strong, full)]) == {"applied": 1, "skipped": 0}
    assert _hidden() == {full: strong}
    [(reason,)] = _sql("SELECT reason FROM article_reprints WHERE article_id = %s", (full,))
    assert reason == "главная с более высокой ступенью балла; судья: Один запуск"


def test_equal_steps_leave_the_choice_to_the_fuller_text(user):
    full = _card(291, TITLE, FIELD, source="EnergyLand")
    other = _card(292, RETOLD, FIELD_RETOLD, source="Агентство")
    _band(full, "useful"), _band(other, "useful")
    _apply([(full, other)], [_same(full, other, full)])
    assert _hidden() == {other: full}


def test_a_stronger_radar_finding_stays_and_the_feed_card_goes_under_it(user):
    article = _card(301, TITLE, FIELD, source="EnergyLand")
    radar = -_radar_card("gas", "Запуск Северного месторождения", summary=FIELD)
    _band(article, "watch"), _band(radar, "strong")
    assert _apply([(radar, article)], [_same(radar, article, article)]) == {"applied": 1, "skipped": 0}
    assert _hidden() == {article: radar}


def test_a_feed_card_reviewed_by_a_person_is_not_hidden_even_by_a_stronger_finding(user):
    article = _card(311, TITLE, FIELD, source="EnergyLand")
    radar = -_radar_card("gas", "Запуск Северного месторождения", summary=FIELD)
    _band(article, "watch"), _band(radar, "strong")
    _sql("INSERT INTO signal_feedback_events (signal_id, event_type, verdict)"
         " SELECT id, 'verdict', 'watch_later' FROM signals WHERE origin_article_id = %s", (article,))
    assert _apply([(radar, article)], [_same(radar, article, article)]) == {"applied": 1, "skipped": 0}
    assert _hidden() == {radar: article}


def test_a_card_of_another_month_does_not_take_over(user):
    """Сильная карточка прошлого месяца главной не становится: событие пропало бы из витрины нынешнего."""
    full = _card(321, TITLE, FIELD, source="EnergyLand")
    strong = _card(322, RETOLD, FIELD_RETOLD, source="Агентство")
    _band(full, "watch"), _band(strong, "strong", seen=datetime.now(timezone.utc) - timedelta(days=40))
    _apply([(full, strong)], [_same(full, strong, full)])
    assert _hidden() == {strong: full}


def test_reviewed_radar_finding_and_a_pair_not_issued_stay(user):
    article = _card(261, TITLE, FIELD, source="EnergyLand")
    reviewed = _radar_card("gas", "Запуск Северного месторождения", summary=FIELD)
    stranger = _radar_card("rig", "Подрядчик расширяет парк установок", summary=RIG)
    _sql("INSERT INTO signal_feedback_events (signal_id, event_type, verdict)"
         " VALUES (%s, 'verdict', 'strong_signal')", (reviewed,))

    applied = _apply([(-reviewed, article)], [_same(-reviewed, article, article), _same(-stranger, article, article)])

    assert applied == {"applied": 0, "skipped": 2}
    assert _sql("SELECT count(*) FROM signals WHERE merged_into_signal_id IS NOT NULL") == [(0,)]


def test_radar_finding_stays_when_the_feed_card_is_no_longer_shown(user):
    article = _card(271, TITLE, FIELD, source="EnergyLand")
    radar = _radar_card("gas", "Запуск Северного месторождения", summary=FIELD)
    _sql("UPDATE articles SET pending_deletion = TRUE WHERE id = %s", (article,))

    assert _apply([(-radar, article)], [_same(-radar, article, article)]) == {"applied": 0, "skipped": 1}
    assert _sql("SELECT merged_into_signal_id FROM signals WHERE id = %s", (radar,)) == [(None,)]

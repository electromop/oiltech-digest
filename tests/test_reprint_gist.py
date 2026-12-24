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
    for ref in (first, second, -radar):
        _band(ref, "useful")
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
    others = (_radar_card("rig", "Подрядчик расширяет парк установок", summary=RIG),
              _radar_card("rig-again", "Вторая автоматическая установка", summary=RIG))
    for signal in (radar, *others):
        _band(-signal, "useful")
    # Баллов у карточки ленты ещё нет: судится пара один раз, а кому остаться, решает ступень, поэтому пара ждёт.
    assert _pairs() == set()
    _band(article, "useful")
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
        (root[0], "сверка с лентой: Один запуск")]


def _band(ref, band):
    """Ступень балла карточки: статья ленты или находка радара (номер со знаком минус)."""
    _sql(f"UPDATE signals SET score_band = %s WHERE {'origin_article_id' if ref > 0 else '-id'} = %s", (band, ref))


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


def test_a_stronger_radar_finding_and_the_feed_card_both_stay(user):
    """Карточку ленты сверка под находку не прячет: у статьи своя пометка и свой выбор «в дайджест», а сильная находка
    за слабой карточкой пропала бы из списка сильных."""
    article = _card(301, TITLE, FIELD, source="EnergyLand")
    radar = -_radar_card("gas", "Запуск Северного месторождения", summary=FIELD)
    _band(article, "watch"), _band(radar, "strong")
    assert _apply([(radar, article)], [_same(radar, article, article)]) == {"applied": 0, "skipped": 1}
    assert _hidden() == {}

    _band(article, "strong")
    assert _apply([(radar, article)], [_same(radar, article, radar)]) == {"applied": 1, "skipped": 0}
    assert _hidden() == {radar: article}


def test_a_scored_card_does_not_go_under_a_copy_still_without_a_score(user):
    """Пересказ приходит до своих баллов и полнее: уйди под него оценённая карточка, её пост снялся бы, а какими будут
    баллы пересказа, ещё неизвестно."""
    scored = _card(331, TITLE, FIELD, source="EnergyLand")
    fresh = _card(332, RETOLD, FIELD_RETOLD, source="Агентство")
    _band(scored, "useful")
    _apply([(scored, fresh)], [_same(scored, fresh, fresh)])
    assert _hidden() == {fresh: scored}


def test_every_retelling_joins_the_whole_group(user):
    """Судья сравнил первую карточку с каждой из двух, а их между собой не видел: у события всё равно одна карточка."""
    first = _card(341, TITLE, FIELD, source="EnergyLand")
    second = _card(342, RETOLD, FIELD_RETOLD, source="Агентство")
    third = _card(343, "Промысел введён в строй", FIELD, source="World Oil")
    _apply([(first, second), (first, third)], [_same(first, second, second), _same(first, third, third)])
    assert _hidden() == {first: third, second: third}


def test_a_shown_card_does_not_go_under_one_outside_the_showcases(user):
    """Главной судья счёл статью, которую «Отбор» отнёс к «другому»: её нет ни в одной витрине."""
    outside = _card(351, TITLE, FIELD, source="EnergyLand")
    shown = _card(352, RETOLD, FIELD_RETOLD, source="Агентство")
    _band(outside, "strong"), _band(shown, "watch")
    _sql("UPDATE signals SET signal_category = 'other' WHERE origin_article_id = %s", (outside,))
    _apply([(outside, shown)], [_same(outside, shown, outside)])
    assert _hidden() == {outside: shown}


def test_the_event_never_disappears_when_a_person_glued_the_feed_card_to_a_finding(user):
    """Человек склеил карточку ленты с находкой радара, потом пришёл новый пересказ. Обе пары «одно событие», полной
    судья счёл прежнюю статью: пометь сверка новую её копией, под спрятанной карточкой оказались бы все."""
    old = _card(361, TITLE, FIELD, source="EnergyLand")
    radar = _radar_card("gas", "Запуск Северного месторождения", summary=FIELD)
    assert repository.mark_signal_merged(_signal(old)[0], radar, "Дубль", respect_review=False)
    new = _card(362, RETOLD, FIELD_RETOLD, source="Агентство")
    for order in ([(-radar, new), (new, old)], [(new, old), (-radar, new)]):
        _apply(order, [_same(a, b, old if old in (a, b) else new) for a, b in order])
        assert _hidden() == {-radar: new, old: new}
        assert _sql("SELECT count(*) FROM article_reprints") == [(0,)]


def test_a_colleague_material_is_left_alone(user):
    article = _card(371, TITLE, FIELD, source="EnergyLand")
    material = _radar_card("material", "Материал коллеги о запуске", summary=FIELD)
    _sql("UPDATE signals SET origin = 'material' WHERE id = %s", (material,))
    assert repository.mark_signal_merged(_signal(article)[0], material, "Дубль", respect_review=False)
    new = _card(372, RETOLD, FIELD_RETOLD, source="Агентство")
    assert _apply([(article, new)], [_same(article, new, new)]) == {"applied": 0, "skipped": 1}
    assert _signal(new)[1] is None


def test_a_weaker_card_rated_by_a_person_neither_hides_nor_hides_the_stronger_one(user):
    """24.12 на проде: эксперт оценил раннюю новость «готовятся принять решение», а карточки о самом решении сильнее.
    Его карточку не прячем, но и сильную за ней тоже: остаются обе. Так же у пары с находкой радара."""
    article = _card(311, TITLE, FIELD, source="EnergyLand")
    strong = _card(312, RETOLD, FIELD_RETOLD, source="Агентство")
    radar = -_radar_card("gas", "Запуск Северного месторождения", summary=FIELD)
    _band(article, "watch"), _band(strong, "strong"), _band(radar, "strong")
    _sql("INSERT INTO signal_feedback_events (signal_id, event_type, verdict)"
         " SELECT id, 'comment_added', 'watch_later' FROM signals WHERE origin_article_id = %s", (article,))
    pairs = [(article, strong), (radar, article)]
    assert _apply(pairs, [_same(article, strong, article), _same(radar, article, article)]) == {
        "applied": 0, "skipped": 2}
    assert _apply(pairs, [_same(article, strong, strong)]) == {"applied": 0, "skipped": 1}
    assert _hidden() == {}

    # Оценённая карточка не слабее: главной становится она, как и раньше.
    _band(strong, "watch")
    assert _apply(pairs, [_same(article, strong, strong)]) == {"applied": 1, "skipped": 0}
    assert _hidden() == {strong: article}


def test_a_stronger_card_of_another_month_neither_takes_over_nor_goes_under(user):
    """Сильная карточка прошлого месяца главной не становится: событие пропало бы из витрины нынешнего. Но и за слабую
    ей уходить нельзя."""
    full = _card(321, TITLE, FIELD, source="EnergyLand")
    strong = _card(322, RETOLD, FIELD_RETOLD, source="Агентство", days_ago=40)
    _band(full, "watch"), _band(strong, "strong")
    assert _apply([(full, strong)], [_same(full, strong, full)]) == {"applied": 0, "skipped": 1}
    assert _hidden() == {}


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

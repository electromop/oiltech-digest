"""Радар через «Отбор» (#131, спека #128), шов 1, контур целиком: задача радара → воркер NL с подставными поиском GPT
и страницами → ядро → шаг «Отбора» → воркер → ядро → «Суть и перевод» → API витрин и разделов отклонённого
(tests/otbor_radar_support.py). Поиск только находит: решает «Отбор».
"""


from oiltech_digest import background_jobs, cli, signal_card, signal_discovery
from oiltech_digest.db import repository
from oiltech_digest.signal_research import LIST_PAGE, PAGE_NOT_FETCHED, UNCONFIRMED_LINK
from tests.otbor_radar_support import DRAFT_SUMMARY, DRAFT_WHY, PAGE_TEXT, event, page, run_radar, summarize
from tests.otbor_support import answer, article, decide, reject, showcase
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import DRILLING, FakeModel, api_get, run_worker, tag, worker
from tests.signal_card_support import admin, user  # noqa: F401: фикстуры

CONTRACT_URL = "https://adnoc.example/news/hail-ghasha-drilling"
CONTRACT_TITLE = "ADNOC Drilling awards SLB a contract to drill 40 wells for Hail and Ghasha"
CONTRACT_RU = "ADNOC Drilling заключила с SLB контракт на бурение 40 скважин"


RU_URL = "https://oilcapital.example/news/gpn-drilling-platform"
RU_TITLE = ("«Газпром нефть» запустила цифровую платформу бурения — Новости о нефти и газе в России и мире - "
            "Нефть и капитал")
RU_EDITED = "«Газпром нефть» запустила цифровую платформу бурения"


def _sections(admin):
    return {card["title"]: card["section_reason"] for card in api_get("/api/signals", admin, section="all")}


def test_business_finding_the_old_search_dropped_reaches_otbor_and_gets_a_russian_title_and_summary(
        user, admin, contour, monkeypatch):
    # Прежний поиск отбросил бы его трижды: «не технология» по своей оценке, технологии не назвал, дата вне периода.
    # Поиск только находит: такую находку решает «Отбор».
    search = run_radar(monkeypatch, [event(CONTRACT_TITLE, CONTRACT_URL, event_kind="not_technology",
                                           technology="", event_date="2024-03-01")],
                       {CONTRACT_URL: page(CONTRACT_TITLE)})

    assert len(search.calls) == 1
    model = decide(monkeypatch, {CONTRACT_TITLE: answer()})

    [call] = model.calls
    # Вход «Отбора» у находки: страница издателя целиком (до 6 000 знаков, а не обрывок в 1 500), её адрес и дата
    # поступления; ни даты события, ни черновых данных модели поиска (тип, компания, суть, «почему важно»).
    assert len(PAGE_TEXT) > 1500 and PAGE_TEXT in call["input"]
    header = call["input"].split("Текст публикации:", 1)[0]
    assert "Источник: adnoc.example" in header and "Дата публикации: не указана" in header
    assert "Ссылки находки: нет" in header
    for draft in (DRAFT_SUMMARY, DRAFT_WHY, "not_technology", "2024-03-01"):
        assert draft not in call["input"]
    # Решение «Отбора», у сигнала радара, витрину выбирает категория: бизнес-находка в бизнес-ленте.
    summary_model = summarize(monkeypatch, {CONTRACT_TITLE: (CONTRACT_RU, "Суть от «Суть и перевод»")})
    card = showcase(user, "business")[CONTRACT_TITLE]
    assert (card["origin"], card["otbor_decision"], card["signal_category"], card["title_ru"], card["summary"]) == (
        "radar", "accept", "business", CONTRACT_RU, "Суть от «Суть и перевод»")
    assert [step["stage"] for step in card["decision_log"]][:2] == ["поиск", "«Отбор»"]
    # «Суть и перевод» получает категорию, связь и применение, но не решение и не обоснование «Отбора».
    [summary_call] = [one for one in summary_model.calls if one["schema"] == "article_summary"]
    assert "category: business" in summary_call["input"] and "oilfield_relevance: direct" in summary_call["input"]
    assert "accept" not in summary_call["input"] and "Программа бурения оператора" not in summary_call["input"]
    assert showcase(user, "technology") == {}


def test_accepted_finding_gets_its_russian_title_edited_by_the_rules(user, contour, monkeypatch):
    """Решение владельца 03.11: русский заголовок принятой находки не по правилам эксперта (#150) правит «Суть и
    перевод», как переводит иноязычный. Заголовок страницы издателя остаётся в title, правленый: в title_ru."""
    run_radar(monkeypatch, [event(RU_TITLE, RU_URL)], {RU_URL: page(RU_TITLE)})
    decide(monkeypatch, {RU_TITLE: answer()})

    model = summarize(monkeypatch, {RU_TITLE: (RU_EDITED, "Суть от «Суть и перевод»")})

    assert [call["schema"] for call in model.calls] == ["article_summary", "article_title_edit"]
    card = showcase(user, "business")[RU_TITLE]
    assert (card["title"], card["title_ru"]) == (RU_TITLE, RU_EDITED)


def test_technical_drops_of_the_search_lie_in_search_sections_and_never_reach_otbor(user, admin, contour, monkeypatch):
    invented, blocked = "https://invented.example/news/1", "https://paywall.example/news/2"
    listing, broken = "https://tgs.example/press-releases", "slb.com/news"
    run_radar(
        monkeypatch,
        [event("Invented drilling record in Oman", invented), event("Paywalled rig contract in Kuwait", blocked),
         event("TGS multi-client survey offshore Brazil", listing), event("Broken link rig news", broken)],
        {listing: page("Press Releases")},
        cited=[blocked, listing])

    model = decide(monkeypatch, {})

    assert model.calls == []
    assert _sections(admin) == {
        "Invented drilling record in Oman": f"Поиск → Ссылка не подтверждена: {UNCONFIRMED_LINK}",
        "Paywalled rig contract in Kuwait": f"Поиск → Текст страницы не получен: {PAGE_NOT_FETCHED}",
        "Press Releases": f"Поиск → Страница-список: {LIST_PAGE}",
        # Причина раздела в короткой причине не повторяется.
        "Broken link rig news": "Поиск → Нет ссылки или заголовка",
    }
    assert showcase(user, "technology") == {} and showcase(user, "business") == {}


def test_mixed_events_is_a_reason_only_for_a_finding_with_several_links(user, admin, contour, monkeypatch):
    first, second = "https://slb.example/news/autonomous-drilling", "https://aramco.example/news/autonomous-drilling"
    single = "https://equinor.example/news/robot-drilling"
    run_radar(monkeypatch,
              [event("SLB starts autonomous drilling for Aramco in 40 wells", first, company="SLB"),
               event("Aramco and SLB begin autonomous drilling in 40 wells", second, company="SLB"),
               event("Equinor tests a drilling robot offshore Norway", single, company="Equinor")],
              {first: page("SLB starts autonomous drilling for Aramco in 40 wells"),
               second: page("Aramco and SLB begin autonomous drilling in 40 wells"),
               single: page("Equinor tests a drilling robot offshore Norway")},
              same_event=True)

    mixed = reject("mixed_events", industry="oilfield_services", oilfield_relevance="direct")
    model = decide(monkeypatch, {"SLB starts autonomous drilling for Aramco in 40 wells": mixed,
                                 "Aramco and SLB begin autonomous drilling in 40 wells": mixed,
                                 "Equinor tests a drilling robot offshore Norway": [mixed, answer(
                                     industry="oil_gas", category="technology")]})

    # «Дедуп» склеил две находки одного события: у главной две ссылки, и «разные события» у неё: решение, а не
    # конфликт. У находки с одной ссылкой та же причина: конфликт шагов и повтор.
    calls = {}
    for call in model.calls:
        calls.setdefault(call["input"].splitlines()[0].split(":", 1)[1].strip(), []).append(call)
    [multi_title] = [title for title in calls if title.endswith("in 40 wells")]
    [multi_call] = calls[multi_title]
    assert "Ссылки находки:\n- " in multi_call["input"] and multi_call["input"].count("\n- ") >= 2
    assert len(calls["Equinor tests a drilling robot offshore Norway"]) == 2
    assert "Прошлый ответ: шаги не сошлись" in calls["Equinor tests a drilling robot offshore Norway"][1]["input"]
    assert _sections(admin)[multi_title].startswith("«Отбор» → Разные события в одной находке")
    assert "Equinor tests a drilling robot offshore Norway" in showcase(user, "technology")


def test_no_cap_on_findings_of_a_topic_every_one_reaches_otbor(user, contour, monkeypatch):
    monkeypatch.setattr(signal_discovery.app_config, "SIGNAL_RESEARCH_EVENTS_PER_TOPIC", 1)
    first, second = "https://slb.example/news/rig", "https://halliburton.example/news/frac"
    run_radar(monkeypatch, [event("SLB opens a rig automation centre in Oman", first),
                            event("Halliburton completes its first electric frac fleet job", second)],
              {first: page("SLB opens a rig automation centre in Oman"),
               second: page("Halliburton completes its first electric frac fleet job")})

    model = decide(monkeypatch, {"SLB opens a rig automation centre in Oman": answer(category="technology"),
                                 "Halliburton completes its first electric frac fleet job": answer(
                                     category="technology")})

    # Потолок числа событий в задании поиска остался, но то, что поиск принёс сверх него, не отрезается.
    assert len(model.calls) == 2


def test_mixed_events_never_lands_on_a_finding_with_one_link_even_when_the_model_insists(
        user, admin, contour, monkeypatch):
    url = "https://equinor.example/news/robot-drilling"
    run_radar(monkeypatch, [event("Equinor tests a drilling robot offshore Norway", url)],
              {url: page("Equinor tests a drilling robot offshore Norway")})

    decide(monkeypatch, {"Equinor tests a drilling robot offshore Norway": reject(
        "mixed_events", industry="oilfield_services", oilfield_relevance="direct")})

    # Модель дважды ставит невозможную причину: отказ остаётся спорным, но без неё: раздел «Без причины».
    assert _sections(admin)["Equinor tests a drilling robot offshore Norway"].startswith(
        "«Отбор» → Без причины (спорное)")


def test_chinese_headline_is_not_a_list_page(user, admin, contour, monkeypatch):
    url = "https://cnpc.example/news/2026/10/20/frac.html"
    title = "中国石油完成首个页岩气压裂作业"
    run_radar(monkeypatch, [event(title, url)], {url: page(title)})

    model = decide(monkeypatch, {title: answer(category="technology")})

    # Иероглиф, слово: короткий по пробелам китайский заголовок новости: не лента и не оглавление.
    assert len(model.calls) == 1 and _sections(admin) == {}


def test_old_worker_build_is_refused_the_radar_run_and_the_otbor_of_findings(user, contour, monkeypatch):
    run_radar(monkeypatch, [event(CONTRACT_TITLE, CONTRACT_URL)], {CONTRACT_URL: page(CONTRACT_TITLE)})
    cli.main(["enqueue-otbor"])
    background_jobs.enqueue_daily_signal_discovery(force=True)

    # Сборка NL контракта 4 не знает ни прогона радара при «Отборе», ни «Ссылок находки» (и повода публикации,
    # #133): задачи она не получает, и они падают с явной причиной (история 50 спеки), а не идут прежней цепочкой
    # мимо «Отбора». Прогону радара с 08.11 нужен контракт 11: путь «Отбора» без поля otbor в задаче.
    assert [worker(queue, contract_number=4).claim() for queue in ("external-ai", "external-agents")] == [None, None]
    with repository.get_connection() as conn:
        failed = conn.execute("SELECT kind, error_message FROM background_jobs WHERE status = 'failed'").fetchall()
    assert sorted(kind for kind, _ in failed) == ["otbor", "signal_discovery"]
    needed = dict(failed)
    assert "нужен контракт 11" in needed["signal_discovery"] and "нужен контракт 7" in needed["otbor"]


def test_summary_by_number_is_not_paid_for_a_finding_otbor_rejected(user, contour, monkeypatch, capsys):
    run_radar(monkeypatch, [event(CONTRACT_TITLE, CONTRACT_URL)], {CONTRACT_URL: page(CONTRACT_TITLE)})
    decide(monkeypatch, {CONTRACT_TITLE: reject("oil_gas_no_link")})
    with repository.get_connection() as conn:
        [signal_id] = [row[0] for row in conn.execute("SELECT id FROM signals WHERE selector = 'otbor'")]
    capsys.readouterr()

    model = summarize(monkeypatch, {CONTRACT_TITLE: (CONTRACT_RU, "суть")})
    cli.main(["enqueue-signal-summary", "--ids", str(signal_id)])
    run_worker("external-ai")

    # Дальше «Отбора» идут только принятые: и по названным номерам.
    assert model.calls == [] and "пропущены" in capsys.readouterr().out


def test_finding_found_again_is_not_decided_twice(user, admin, contour, monkeypatch):
    run_radar(monkeypatch, [event(CONTRACT_TITLE, CONTRACT_URL)], {CONTRACT_URL: page(CONTRACT_TITLE)})
    decide(monkeypatch, {CONTRACT_TITLE: answer()})

    run_radar(monkeypatch, [event(CONTRACT_TITLE, CONTRACT_URL)], {CONTRACT_URL: page(CONTRACT_TITLE)})
    again = decide(monkeypatch, {CONTRACT_TITLE: answer()})

    assert again.calls == []
    assert [card["otbor_decision"] for card in showcase(user, "business").values()] == ["accept"]


def test_finding_waiting_for_otbor_is_shown_nowhere_and_gets_no_card(user, admin, contour, monkeypatch):
    run_radar(monkeypatch, [event(CONTRACT_TITLE, CONTRACT_URL)], {CONTRACT_URL: page(CONTRACT_TITLE)})
    monkeypatch.setattr(signal_card.config, "SIGNAL_CARD_ENABLED", True)
    monkeypatch.setattr(signal_card.config, "SIGNAL_CARD_MODEL", "gpt-5.5")
    model = FakeModel({})
    monkeypatch.setattr(signal_card, "make_client", lambda: model)

    cli.main(["enqueue-signal-cards"])
    run_worker("external-ai")

    assert showcase(user, "technology") == {} and showcase(user, "business") == {}
    assert _sections(admin) == {}
    # «Карточка» берёт только принятое «Отбором»: ждущей его решения находке модель не платится.
    assert model.calls == []


# --- Блок А5 схемы агентов (04.11): находка события, которое уже есть в ленте, ссылка его карточки ----------------

FEED_TITLE = "ADNOC Drilling заключила с SLB контракт на бурение 40 скважин Hail и Ghasha"


def _last_seen(signal_id):
    with repository.get_connection() as conn:
        return conn.execute("SELECT last_seen_at FROM signals WHERE id = %s", (signal_id,)).fetchone()[0]


def test_finding_of_an_event_already_in_the_feed_becomes_a_link_of_its_card_and_skips_otbor(
        user, contour, monkeypatch):
    # Статья сбора, принятая «Отбором», видимая карточка бизнес-ленты.
    article(FEED_TITLE, PAGE_TEXT)
    decide(monkeypatch, {FEED_TITLE: answer()})
    [feed_card] = showcase(user, "business").values()
    seen = _last_seen(feed_card["id"])

    # Поиск нашёл то же событие на сайте оператора: заголовок страницы английский, русский заголовок модели поиска:
    # как у статьи ленты. Судья «Дедупа» говорит «одно событие».
    run_radar(monkeypatch, [event(FEED_TITLE, CONTRACT_URL)], {CONTRACT_URL: page(CONTRACT_TITLE)}, same_event=True)
    otbor_model = decide(monkeypatch, {})

    # Второй карточки нет, «Отбор» за находку не платится: её ссылка: публикация карточки ленты.
    assert otbor_model.calls == []
    [card] = showcase(user, "business").values()
    assert card["id"] == feed_card["id"]
    assert CONTRACT_URL in {item["source_url"] for item in card["evidence"]}
    step = card["decision_log"][-1]
    assert step["stage"] == "«Дедуп»" and CONTRACT_TITLE in step["text"] and "adnoc.example" in step["text"]
    # Радар эту карточку не находил: время сигнала ленты (сортировка витрин) не сдвигается.
    assert _last_seen(card["id"]) == seen
    with repository.get_connection() as conn:
        assert conn.execute("SELECT count(*) FROM signals WHERE origin = 'radar'").fetchone()[0] == 0

    # Та же находка следующего прогона строку в «Ходе решения» не повторяет.
    run_radar(monkeypatch, [event(FEED_TITLE, CONTRACT_URL)], {CONTRACT_URL: page(CONTRACT_TITLE)}, same_event=True)
    [card] = showcase(user, "business").values()
    assert [one["stage"] for one in card["decision_log"]].count("«Дедуп»") == 1

    # Судья следующего прогона ответил «разные» (или вызов сбоил): ссылку держит карточка ленты, находка найдена снова:
    # второй карточки, «Отбора» за неё и переезда ссылки нет.
    run_radar(monkeypatch, [event(FEED_TITLE, CONTRACT_URL)], {CONTRACT_URL: page(CONTRACT_TITLE)}, same_event=False)
    assert decide(monkeypatch, {}).calls == []
    [card] = showcase(user, "business").values()
    assert card["id"] == feed_card["id"] and CONTRACT_URL in {item["source_url"] for item in card["evidence"]}
    with repository.get_connection() as conn:
        assert conn.execute("SELECT count(*) FROM signals WHERE origin = 'radar'").fetchone()[0] == 0


def test_finding_whose_feed_card_hid_during_the_run_becomes_its_own_card(user, contour, monkeypatch):
    feed_article = article(FEED_TITLE, PAGE_TEXT)
    decide(monkeypatch, {FEED_TITLE: answer()})

    def hide_the_feed_article(url):
        # Пока шёл прогон, статью ленты пометили на удаление: её сигнал скрылся после снимка.
        with repository.get_connection() as conn:
            conn.execute("UPDATE articles SET pending_deletion = TRUE WHERE id = %s", (feed_article,))
            conn.commit()

    run_radar(monkeypatch, [event(FEED_TITLE, CONTRACT_URL)], {CONTRACT_URL: page(CONTRACT_TITLE)}, same_event=True,
              on_fetch=hide_the_feed_article)
    model = decide(monkeypatch, {CONTRACT_TITLE: answer()})

    # В скрытый сигнал находка не уходит (пропала бы с экранов): своей карточкой, её решил «Отбор».
    assert len(model.calls) == 1
    [card] = showcase(user, "business").values()
    assert card["origin"] == "radar" and CONTRACT_URL in {item["source_url"] for item in card["evidence"]}


def test_worker_build_with_the_old_chain_gets_no_radar_run(user, contour, monkeypatch):
    tag(DRILLING)
    background_jobs.enqueue_daily_signal_discovery(force=True)

    # Сборка контракта 10 по задаче без поля otbor прогнала бы прежнюю цепочку (судья, ревью пачки, Brave), а ядро
    # записало бы её ответы находками для «Отбора». Задачу она не получает, задача падает с причиной.
    assert worker("external-agents", contract_number=10).claim() is None
    with repository.get_connection() as conn:
        [(error,)] = conn.execute("SELECT error_message FROM background_jobs WHERE status = 'failed'").fetchall()
    assert "нужен контракт 11" in error


def _return_by_admin(admin, signal_id):
    """«Вернуть» из «Отклонённых»: решение человека в полях «Отбора»."""
    from fastapi.testclient import TestClient

    from oiltech_digest import api

    api.app.dependency_overrides[api.require_admin] = lambda: admin
    try:
        response = TestClient(api.app).post(f"/api/signals/{signal_id}/return", json={
            "industry": "oil_gas", "oilfield_relevance": "direct", "oilfield_application": "",
            "signal_category": "business"})
    finally:
        api.app.dependency_overrides.pop(api.require_admin, None)
    assert response.status_code == 200, response.text


def test_finding_decided_by_the_agent_is_repeated_by_number_and_one_decided_by_a_person_is_not(
        user, admin, contour, monkeypatch, capsys):
    other_url, other_title = "https://adnoc.example/news/other", "ADNOC Drilling reports quarterly drilling activity"
    run_radar(monkeypatch, [event(CONTRACT_TITLE, CONTRACT_URL), event(other_title, other_url)],
              {CONTRACT_URL: page(CONTRACT_TITLE), other_url: page(other_title)})
    # Спорное у агента: «другая отрасль и прямая связь» и после повтора на воркере.
    elsewhere = answer(industry="other_industry")
    decide(monkeypatch, {CONTRACT_TITLE: [elsewhere, elsewhere], other_title: reject("oil_gas_no_link")})
    with repository.get_connection() as conn:
        ids = dict(conn.execute("SELECT title, id FROM signals WHERE selector = 'otbor'").fetchall())
    with repository.get_connection() as conn:
        before = conn.execute("SELECT otbor_decision, otbor_disputed IS NOT NULL FROM signals WHERE id = %s",
                              (ids[CONTRACT_TITLE],)).fetchone()
    assert before == ("accept", True)
    _return_by_admin(admin, ids[other_title])
    capsys.readouterr()

    model = decide(monkeypatch, {CONTRACT_TITLE: answer(industry="oilfield_services"),
                                 other_title: reject("oil_gas_no_link")},
                   "--signal-ids", f"{ids[CONTRACT_TITLE]},{ids[other_title]}")

    asked = [call["input"] for call in model.calls]
    assert len(asked) == 1 and f"Заголовок: {CONTRACT_TITLE}" in asked[0]
    out = capsys.readouterr().out
    assert f"сигналы [{ids[other_title]}]" in out and "решены человеком" in out
    with repository.get_connection() as conn:
        decided = conn.execute("SELECT industry, otbor_disputed FROM signals WHERE id = %s",
                               (ids[CONTRACT_TITLE],)).fetchone()
    assert decided == ("oilfield_services", None)

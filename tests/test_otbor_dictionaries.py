"""Справочники «Отбора» новой версии и таблица конфликтов шагов (#133, спека #128).

Таблица конфликтов шагов (otbor_answer.DECISION_STEPS) опирается на коды справочника: новая версия, сменившая код
причины, правит таблицу в том же изменении. Проверка, через контур (шов 1: воркер «Отбора» на подставной модели,
запись ядром): каждая причина справочника проходит без пометки «спорное», а причина без строки таблицы: конфликт
шагов, и решение остаётся спорным. Правила справочников утверждает владелец (решение 29 журнала гриля, 23.10).
"""

from __future__ import annotations

from oiltech_digest import otbor
from oiltech_digest.db import connection, feed_signals
from oiltech_digest.otbor_answer import ACCEPT, DECISION_STEPS, MIXED_EVENTS, REJECT, codes
from oiltech_digest.otbor_pack_format import load_dictionaries
from tests.otbor_support import answer, article, decide, reject
from tests.otbor_support import contour  # noqa: F401: фикстура
from tests.signal_card_support import user  # noqa: F401: фикстура

NEW_REASON = "listing_page"


def _rules(*blocks):
    """Правила значений справочника по коду: {код: правило}."""
    dictionaries = load_dictionaries()
    return {value["code"]: value["rule"] for block in blocks for value in dictionaries[block]["values"]}


def _decided(article_id):
    with connection.get_connection() as conn:
        return conn.execute("SELECT otbor_decision, reject_reason, otbor_disputed FROM signals WHERE signal_key = %s",
                            (f"{feed_signals.FEED_KEY_PREFIX}{article_id}",)).fetchone()


def _category(article_id):
    with connection.get_connection() as conn:
        return tuple(conn.execute("SELECT signal_category FROM signals WHERE signal_key = %s",
                                  (f"{feed_signals.FEED_KEY_PREFIX}{article_id}",)).fetchone())


def test_every_reason_passes_the_contour_and_a_reason_missing_from_the_table_is_disputed(user, contour, monkeypatch):
    current = load_dictionaries()
    # Новая версия справочника с причиной, которую таблицу конфликтов забыли дополнить.
    extended = {**current, "reject_reason": {**current["reject_reason"], "values": [
        *current["reject_reason"]["values"],
        {"code": NEW_REASON, "label": "Страница-список", "rule": "Лента нескольких публикаций.", "examples": []}]}}
    monkeypatch.setattr(otbor, "load_dictionaries", lambda: extended)
    answers, articles = {}, {}
    for code in codes(extended, "reject_reason"):
        if code == MIXED_EVENTS:
            continue  # только у находки с двумя и более ссылками (#131)
        # Отрасль и связь, которые строка таблицы допускает (нет строки, любые: тогда конфликт даст сама таблица).
        industries, relevances = DECISION_STEPS.get(code, (None, None))
        industry = sorted(industries or codes(extended, "industry"))[0]
        relevance = sorted(relevances or {"none"})[0]
        title = f"Отказ: {code}"
        articles[code] = article(title, f"Публикация, которую «Отбор» отклоняет по причине {code}.")
        answers[title] = reject(code, industry=industry, oilfield_relevance=relevance)

    decide(monkeypatch, answers)

    for code in codes(current, "reject_reason"):
        if code != MIXED_EVENTS:
            assert _decided(articles[code]) == (REJECT, code, None), code
    decision, reason, disputed = _decided(articles[NEW_REASON])
    assert (decision, reason) == (REJECT, NEW_REASON)
    assert "причины «Страница-список» нет в таблице конфликтов шагов" in disputed


def test_new_version_carries_the_rules_the_owner_approved():
    # Правки эксперта, принятые владельцем 23.10 (решение 29): граница прямой связи шире, переносимая: и из смежных
    # операций нефтегаза, «разные события»: только по содержательным ссылкам.
    rule = _rules("oilfield_relevance", "reject_reason")
    assert "ремонтных и обеспечивающих работ на нефтегазовом объекте" in rule["direct"]
    assert "программу работ заказчика" in rule["direct"] and "названное в тексте" in rule["direct"]
    assert "смежных операций нефтегаза (переработка, транспорт, хранение)" in rule["transferable"]
    assert "заказ работ или услуг для самого нефтегазового объекта" in rule["transferable"]
    assert "двумя и более ссылками" in rule["mixed_events"] and "общую страницу" in rule["mixed_events"]


def test_no_example_teaches_to_reject_by_the_headline():
    # Связь решает содержание, а не заголовок: заметка о ценах с названной в тексте остановкой промыслов: прямая.
    # Поэтому заголовок о ценах нефти не стоит примером ни в одном списке.
    examples = [example for block in load_dictionaries().values() if isinstance(block, dict)
                for value in block.get("values") or [] for example in value.get("examples") or []]
    assert examples and not any(example.startswith(("Нефть дешевеет", "Котировки нефти")) for example in examples)


def test_every_occasion_names_its_link_from_the_relevance_codes():
    # Список поводов публикации (решение владельца 26.10): правило связи: таблица в справочнике, а не абзац подсказки.
    dictionaries = load_dictionaries()
    relevances = set(codes(dictionaries, "oilfield_relevance"))
    occasions = dictionaries["occasion"]["values"]
    assert occasions and all(value["relevances"] and set(value["relevances"]) <= relevances for value in occasions)
    # Каждая связь достижима, а у «прямой» и «нет связи» есть поводы, которые дают только её.
    assert {code for value in occasions for code in value["relevances"]} == relevances
    assert {"direct", "none"} <= {value["relevances"][0] for value in occasions if len(value["relevances"]) == 1}


def test_an_occasion_with_one_link_overrides_the_models_link_through_one_retry(user, contour, monkeypatch):
    deal = article("Слияние операторов", "Две нефтедобывающие компании объявили о слиянии.")
    stubborn = article("Покупка доли", "Компания купила долю в нефтеперерабатывающем активе.")
    # Модель узнала сделку, но связь поставила по заголовку: «нет связи»: повод это не допускает.
    by_headline = reject("oil_gas_no_link", occasion="asset_deal")
    model = decide(monkeypatch, {"Слияние операторов": [by_headline, answer(occasion="asset_deal")],
                                 "Покупка доли": [by_headline, by_headline]})

    retried = [call["input"] for call in model.calls if call["input"].startswith("Заголовок: Слияние")]
    conflict = "повод публикации «Сделка (M&A)» даёт связь «прямая», а не «нет связи»"
    assert len(retried) == 2 and conflict in retried[1]
    assert _decided(deal) == (ACCEPT, None, None)
    decision, reason, disputed = _decided(stubborn)
    assert (decision, reason) == (REJECT, "oil_gas_no_link")
    assert conflict in disputed


def test_service_results_partnership_and_service_lines_carry_the_owner_rules():
    # Решение владельца 04.11 (проверка #134 и замечания эксперта 26.10): итоги нефтесервисной компании и партнёрство
    # с названными работами получают свои поводы с прямой связью, расширение линейки услуг считается бизнесом,
    # описанное в тексте применение в нефтегазе даёт прямую связь.
    occasion = {value["code"]: value for value in load_dictionaries()["occasion"]["values"]}
    assert occasion["oilfield_results"]["relevances"] == occasion["partnership"]["relevances"] == ["direct"]
    assert "Итоги нефтегазовой компании это «Рынок и финансы»" in occasion["oilfield_results"]["rule"]
    assert "Переговоры, визиты и намерения без названных работ" in occasion["partnership"]["rule"]
    assert "выплаты акционерам нефтегазовых компаний" in occasion["market_finance"]["rule"]
    assert "повод «Работы и технологии нефтесервиса», связь прямая" in occasion["other_tech"]["rule"]
    rule = _rules("oilfield_relevance", "reject_reason", "category")
    assert "финансовая отчётность нефтегазовых компаний" in rule["direct"]
    assert "итоги, прогнозы и заказы нефтесервисной компании дают прямую связь" in rule["direct"]
    assert "упоминания нефтегаза в перечне отраслей для этого мало" in rule["direct"]
    assert "расширение линейки услуг" in rule["business"]
    assert "с уже известной технологией, это бизнес" in rule["technology"]
    assert "финансовая отчётность нефтегазовых компаний" in rule["oil_gas_no_link"]
    assert "этой причиной не отклоняются" in rule["oil_gas_no_link"]


def test_results_of_a_service_company_are_taken_and_of_an_oil_company_are_not(user, contour, monkeypatch):
    service = article("Итоги сервисной компании", "Сервисная компания отчиталась о росте выручки и заказов на бурение.")
    oil = article("Итоги нефтяной компании", "Нефтяная компания увеличила прибыль и дивиденды.")
    contractor = article("Итоги подрядчика", "Подрядчик по ГРП отчитался о квартале.")
    # Прежний ответ о подрядчике (нефтесервис, «Рынок и финансы», «нефтегаз без связи») ловится конфликтом шагов.
    by_old_rules = reject("oil_gas_no_link", industry="oilfield_services", occasion="market_finance")
    decide(monkeypatch, {"Итоги сервисной компании": answer(industry="oilfield_services", occasion="oilfield_results"),
                         "Итоги нефтяной компании": reject("oil_gas_no_link", occasion="market_finance"),
                         "Итоги подрядчика": [by_old_rules, by_old_rules]})

    assert _decided(service) == (ACCEPT, None, None)
    assert _decided(oil) == (REJECT, "oil_gas_no_link", None)
    decision, reason, disputed = _decided(contractor)
    assert (decision, reason) == (REJECT, "oil_gas_no_link") and "при отрасли «нефтесервис»" in disputed


def test_oil_and_gas_application_and_workforce_practice_carry_the_owner_rules():
    # Решение владельца 04.12 и 06.12: применение, описанное в тексте у нефтегазовых операторов, ставит отрасль
    # «нефтесервис» участнику из другой отрасли, нефтегазовая компания остаётся «нефтегазом» (пара «другая отрасль и прямая связь» остаётся конфликтом шагов); кадры и управленческие практики
    # получают свой повод: прямая у нефтесервиса, переносимая у нефтегаза и другой отрасли, «другое»; ярмарка
    # вакансий и рейтинг без практики: «Корпоративное и реклама».
    dictionaries = load_dictionaries()
    assert dictionaries["version"] == "2026-12-04.1"
    industry = dictionaries["industry"]["rule"]
    assert "если главный участник из другой отрасли, а публикация сама описывает применение его технологии" in industry
    assert "Нефтегазовая компания остаётся «нефтегазом»." in industry and "даже когда" not in industry
    rule = _rules("industry", "oilfield_relevance", "reject_reason", "category")
    assert "Сюда же технология или работы участника из другой отрасли" in rule["oilfield_services"]
    assert "если текст не описывает применение у нефтегазовых операторов" in rule["other_industry"]
    assert "связь прямая и у технологии из другой отрасли, а отрасль «нефтесервис»" in rule["direct"]
    assert "опросы специалистов с выводами о практике) тоже переносима, если понятна задача нефтесервиса" \
        in rule["transferable"]
    assert "у самой нефтесервисной компании связь прямая" in rule["transferable"]
    assert "ярмарки вакансий, карьерные туры и набор на стажировку" in rule["corporate_promo"]
    assert "опросы специалистов" in rule["other"]
    occasion = {value["code"]: value for value in dictionaries["occasion"]["values"]}
    assert "это не перенос: отрасль «нефтесервис», повод «Работы и технологии нефтесервиса»" \
        in occasion["other_tech"]["rule"]
    practice = occasion["workforce_practice"]
    assert practice["label"] == "Кадры и управленческие практики"
    assert practice["relevances"] == ["direct", "transferable", "none"]
    assert "У нефтесервисной компании связь прямая; у нефтегаза и другой отрасли переносимая" in practice["rule"]
    assert "Ярмарка вакансий, карьерный тур, набор на стажировку и рейтинг" in practice["rule"]
    assert practice["rule"].endswith("Новая технология, оборудование или система для работ это не практика: повод "
                                     "«Работы и технологии нефтесервиса».")
    assert "кадры" not in occasion["other_event"]["rule"].split("Кадры и обучение")[0]
    # Повод встал сразу за «Технологией или практикой другой отрасли».
    order = [value["code"] for value in dictionaries["occasion"]["values"]]
    assert order.index("workforce_practice") == order.index("other_tech") + 1


def test_workforce_practice_is_taken_as_other_and_its_links_follow_the_industry(user, contour, monkeypatch):
    crews = article("Обучение бригад", "Сервисная компания запустила программу подготовки буровых бригад.")
    nuclear = article("Подготовка кадров", "Атомная госкорпорация связала вузы и работодателей в подготовке кадров.")
    plant = article("Опыт завода", "Завод перестроил организацию смен и обучение наладчиков.")
    practice = {"occasion": "workforce_practice", "category": "other"}
    # Новый повод не открывает пару «другая отрасль и прямая связь»: она по-прежнему конфликт шагов.
    direct_elsewhere = answer(industry="other_industry", **practice)
    decide(monkeypatch, {
        "Обучение бригад": answer(industry="oilfield_services", **practice),
        "Подготовка кадров": answer(industry="other_industry", oilfield_relevance="transferable",
                                    oilfield_application="Подготовка буровых бригад вместе с вузами", **practice),
        "Опыт завода": [direct_elsewhere, direct_elsewhere],
    })

    assert _decided(crews) == (ACCEPT, None, None)
    assert _decided(nuclear) == (ACCEPT, None, None)
    assert _category(crews) == _category(nuclear) == ("other", )
    decision, reason, disputed = _decided(plant)
    assert (decision, reason) == (ACCEPT, None) and "прямая связь у другой отрасли" in disputed

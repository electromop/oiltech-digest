"""Правило связи раздела «Конференции»: какая публикация называет мероприятие, а какая говорит о другом годе, стоит подписью
под фото или ссылкой на чужую статью. Тексты выдуманные."""

from datetime import date
import time

import pytest

from oiltech_digest.industry_event_links import Edition, Publication, named, search_pattern

ADIPEC = Edition(names=("ADIPEC",), starts_on=date(2026, 11, 2), ends_on=date(2026, 11, 5))
FORUM = Edition(names=("РЭН", "Российская энергетическая неделя"), starts_on=date(2026, 10, 14), ends_on=date(2026, 10, 16))


def _article(title="Новость отрасли", body="", *, day=date(2026, 11, 3), title_ru=None):
    return Publication(title=title, title_ru=title_ru, body=body, day=day)


def test_name_in_the_title_or_in_the_text_links_the_publication():
    assert named(ADIPEC, _article("Буровая компания показала установку на ADIPEC")) == "title"
    assert named(ADIPEC, _article(body="Соглашение подписали на выставке ADIPEC в Абу-Даби.")) == "body"
    assert named(ADIPEC, _article("Rig unveiled", title_ru="На ADIPEC показали буровую")) == "title"
    assert named(ADIPEC, _article(body="Соглашение подписали на выставке в Абу-Даби.")) is None


def test_russian_name_is_found_in_any_case_form():
    text = "На площадке Российской энергетической недели прошла сессия о сервисе."
    assert named(FORUM, _article(body=text, day=date(2026, 10, 15))) == "body"
    assert named(FORUM, _article(body="Российская энергетика за неделю подорожала.", day=date(2026, 10, 15))) is None


def test_short_abbreviation_is_a_separate_word_in_capitals():
    ons = Edition(names=("ONS",), starts_on=date(2026, 8, 24), ends_on=date(2026, 8, 27))
    day = date(2026, 8, 25)
    assert named(ons, _article(body="Стенд открыли на ONS в Ставангере.", day=day)) == "body"
    assert named(ons, _article(body="Ons ANNONS och KONSERN, solutions.", day=day)) is None


def test_abbreviation_in_small_letters_counts_only_next_to_its_year():
    """Хэштеги пишут строчными: «#рэн-2026»."""
    day = date(2026, 10, 15)
    assert named(FORUM, _article(body="Итоги дня #сервис #рэн-2026 #бурение.", day=day)) == "body"
    assert named(FORUM, _article(body="Слово рэн без года ничего не значит.", day=day)) is None


@pytest.mark.parametrize("text", [
    "Инженер впервые выступил на ADIPEC 2019 с докладом.",
    "Премию вручили на ADIPEC-2025.",
    "Пост с меткой #ADIPEC2025 собрал отклики.",
    "The award was presented at ADIPEC in Abu Dhabi on 3 November 2025.",
    "Guests stand at the booth during the ADIPEC conference on 3 November, 2025.",
    "Building on the momentum of ADIPEC Milan in 2025, the company grew.",
    "Предыдущую версию показали на ADIPEC в 2025 г. и доработали.",
    "Судно назвали в рамках выставки ADIPEC (ADIPEC-2022) при заказчике.",
    "The method was described at the 2025 ADIPEC conference.",
    "Меморандум подписан в ноябре 2025 года на ADIPEC.",
    "В 2025 году на ADIPEC стенда не было.",
])
def test_another_year_next_to_the_name_is_another_edition(text):
    assert named(ADIPEC, _article(body=text)) is None


@pytest.mark.parametrize("text", [
    "ADIPEC посетят более 2000 делегатов.",
    "На ADIPEC компания показала установку, которую выпускает с 2023 года.",
    "На ADIPEC глава компании заявил, что в 2025 году добыча выросла.",
    "По итогам 2025 года выручка выросла, сообщили на ADIPEC.",
    "Планы до 2030 года на ADIPEC назвали реалистичными.",
    "ADIPEC delegates discussed the oil market 2025 review.",
])
def test_a_year_that_is_not_of_the_event_does_not_matter(text):
    assert named(ADIPEC, _article(body=text)) == "body"


def test_year_written_together_with_the_name():
    """Так пишут в постах и хэштегах, часто в заголовке."""
    assert named(ADIPEC, _article("New orders at ADIPEC2026: rigs")) == "title"
    assert named(ADIPEC, _article(body="Стенд готов #буровая #ADIPEC2026", day=date(2026, 6, 1))) == "body"


def test_year_before_the_name_is_its_own_too():
    """«the 2026 ADIPEC»: год впереди тоже свой, анонс за полгода засчитан."""
    assert named(ADIPEC, _article(body="Call for papers for the 2026 ADIPEC is open.", day=date(2026, 6, 1))) == "body"


def test_lines_of_a_post_without_full_stops_are_not_a_column_of_links():
    """Столбик ссылок бывает внизу страницы сайта, а в постах точку в конце строки не ставят."""
    post = "Приглашаем на стенд\nНаша команда на ADIPEC ждёт вас\nПавильон 8, стенд 110"
    page = _article(body=post)
    assert named(ADIPEC, page) is None
    assert named(ADIPEC, Publication(title=page.title, day=page.day, body=post, page=False)) == "body"


def test_long_page_with_thousands_of_mentions_is_read_quickly():
    """Время разбора растёт с длиной страницы, а не с её квадратом: шаг планировщика на ней не встаёт."""
    body = "На ADIPEC новый контракт\n" * 8000
    started = time.perf_counter()
    assert named(ADIPEC, _article(body=body)) is None
    assert time.perf_counter() - started < 2


@pytest.mark.parametrize("text", [
    "Paper OTC 36051 describes the pilot.", "Intelligent pressure control, OTC-30828-MS, May 2020.", "The TP-OTC company took part."])
def test_paper_number_and_a_part_of_another_name_are_not_the_event(text):
    """Доклады нумеруют именем конференции, а «TP-OTC» другая компания."""
    otc = Edition(names=("OTC",), starts_on=date(2027, 5, 3), ends_on=date(2027, 5, 6))
    assert named(otc, _article(body=text, day=date(2027, 5, 4))) is None
    assert named(otc, _article(body="Shown at OTC in Houston.", day=date(2027, 5, 4))) == "body"


def test_name_without_letters_names_nothing():
    """«...» или кавычки вместо названия подошли бы к любой публикации."""
    empty = Edition(names=("...", "«»", "ADIPEC"), starts_on=ADIPEC.starts_on, ends_on=ADIPEC.ends_on)
    assert named(empty, _article(body="Соглашение подписали... в Абу-Даби.")) is None
    assert search_pattern(empty.names) == search_pattern(ADIPEC.names)


def test_mention_of_this_year_wins_over_the_past_one_in_the_same_text():
    text = "На ADIPEC 2025 договор только обсуждали. На ADIPEC 2026 его подписали."
    assert named(ADIPEC, _article(body=text)) == "body"


def test_photo_caption_is_not_a_mention():
    text = "The minister speaks during a session at ADIPEC in Abu Dhabi. Photo: AGENCY"
    assert named(ADIPEC, _article(body=text.replace(". Photo", " Photo"))) is None


def test_column_of_headlines_of_other_articles_is_not_a_mention():
    body = ("Компания завершила бурение скважины на шельфе и передала её заказчику.\n"
            "Новый танкер спущен на воду\nНа ADIPEC подписан контракт на сервис\nЦены на сталь снизились")
    assert named(ADIPEC, _article(body=body)) is None


def test_title_counts_even_when_it_looks_like_a_headline():
    assert named(ADIPEC, _article("На ADIPEC подписан контракт на сервис", body="Новый танкер спущен\nЦены снизились")) == "title"


@pytest.mark.parametrize(("day", "linked"), [
    (date(2026, 10, 11), False), (date(2026, 10, 12), True), (date(2027, 2, 3), True), (date(2027, 2, 4), False)])
def test_name_without_a_year_links_from_three_weeks_before_to_ninety_days_after(day, linked):
    assert bool(named(ADIPEC, _article(body="Стенд для ADIPEC собран.", day=day))) is linked


@pytest.mark.parametrize(("day", "linked"), [
    (date(2026, 5, 5), False), (date(2026, 5, 6), True), (date(2027, 5, 4), True), (date(2027, 5, 5), False)])
def test_name_with_its_year_links_within_half_a_year(day, linked):
    assert bool(named(ADIPEC, _article(body="Программа ADIPEC 2026 объявлена.", day=day))) is linked


def test_name_written_with_a_year_needs_that_year():
    """«Нефтегаз» обычное слово: такое имя администратор пишет вместе с годом, и без года оно не мероприятие."""
    expo = Edition(names=("Нефтегаз-2027",), starts_on=date(2027, 4, 12), ends_on=date(2027, 4, 15))
    day = date(2027, 4, 13)
    assert named(expo, _article(body="Стенд показали на «Нефтегаз-2027».", day=day)) == "body"
    assert named(expo, _article(body="Выставка «Нефтегаз 2027» открылась.", day=day)) == "body"
    assert named(expo, _article(body="Рынок нефтегаза вырос.", day=day)) is None
    assert named(expo, _article(body="На «Нефтегаз-2026» показали другое.", day=day)) is None


def test_ampersand_and_the_word_and_are_the_same():
    rio = Edition(names=("Rio Oil & Gas",), starts_on=date(2026, 9, 21), ends_on=date(2026, 9, 24))
    for text in ("Signed at Rio Oil and Gas.", "Signed at Rio Oil & Gas.", "Signed at Rio Oil &amp; Gas."):
        assert named(rio, _article(body=text, day=date(2026, 9, 22))) == "body"


def test_dots_inside_a_name_of_common_words_are_required():
    expo = Edition(names=("Газ. Нефть. Технологии",), starts_on=date(2027, 5, 25), ends_on=date(2027, 5, 28))
    day = date(2027, 5, 26)
    assert named(expo, _article(body="В Уфе открылась выставка «Газ. Нефть. Технологии».", day=day)) == "body"
    assert named(expo, _article(body="Газ, нефть, технологии: обзор рынка.", day=day)) is None


def test_name_of_one_common_word_starts_with_a_capital():
    model = Edition(names=("Геомодель",), starts_on=date(2027, 9, 6), ends_on=date(2027, 9, 9))
    day = date(2027, 9, 7)
    assert named(model, _article(body="Доклад представили на конференции «Геомодель».", day=day)) == "body"
    assert named(model, _article(body="Построена геомодель месторождения.", day=day)) is None

"""«Не оценено мной»: карточки без записи блока ОС этой учётки и число оставшихся в той же выборке.

Часы окна ленты заморожены на 29.09 12:00 МСК (фикстура issue): сентябрь открыт. Отметка ставится тем же путём, что
с сайта (форма ОС, POST /api/signals/feedback), и лежит в журнале обратной связи."""

from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.os_journal_support import business, journal, mark


def _unrated(person, **params):
    response = person.get("/api/signals", params={"showcase": "business", "month": "all", "unrated": "true",
                                                    "limit": 200, **params})
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()]


def _summary(person, **params):
    response = person.get("/api/signals/summary", params={"showcase": "business", "month": "all", **params})
    assert response.status_code == 200, response.text
    return response.json()


def test_my_mark_takes_the_card_out_of_my_unrated_and_not_out_of_a_colleagues(issue):
    analyst, colleague = issue["analyst"], issue["colleague"]
    hi, mid, low = business(issue["a"]["hi"]), business(issue["a"]["mid"]), business(issue["a"]["low"])
    assert set(_unrated(colleague)) == {hi, mid, low}
    assert _summary(colleague)["unrated"] == 3
    mark(colleague, hi, verdict="approved", comment="по делу")
    assert set(_unrated(colleague)) == {mid, low}
    assert set(_unrated(analyst)) == {hi, mid, low}
    assert _summary(colleague)["unrated"] == 2
    assert _summary(colleague, unrated="true")["matching"] == 2
    # Отметка легла тем же путём, что с сайта: она в журнале обратной связи.
    assert any(entry.get("signal_id") == hi for entry in journal(issue["admin"], week="all"))


def test_digest_mark_is_not_a_rating(issue):
    colleague = issue["colleague"]
    hi = business(issue["a"]["hi"])
    colleague.mark_signal(hi)
    assert hi in _unrated(colleague)


def test_unrated_counter_follows_the_other_filters(issue):
    colleague = issue["colleague"]
    business(issue["a"]["hi"], theme="Бурение")
    business(issue["a"]["mid"], theme="Добыча")
    assert _summary(colleague, theme="Бурение")["unrated"] == 1
    assert _summary(colleague)["unrated"] == 2


def test_unrated_is_counted_for_whoever_asks(issue):
    colleague, analyst = issue["colleague"], issue["analyst"]
    hi = business(issue["a"]["hi"])
    mark(analyst, hi, verdict="reject", reason="шум")
    assert _summary(colleague)["unrated"] == 1
    assert _summary(analyst)["unrated"] == 0


def test_any_saved_form_counts_as_rated_even_a_title_edit_alone(issue):
    # Правка заголовка администратором без оценки применяется сразу и блоком не считается, но форму он сохранил:
    # карточка уходит из его «Не оценено мной», а не возвращается в очередь.
    admin = issue["admin"]
    hi = business(issue["a"]["hi"])
    mark(admin, hi, corrected_title="Подрядчик по ГРП получил контракт на три года")
    assert hi not in _unrated(admin)


def test_unrated_counter_searches_the_title_people_corrected_and_reuses_the_filtered_count(issue):
    # Поиск идёт и по правкам людей: число по слову из правленого заголовка то же, что и выборка. С включённым
    # фильтром «Не оценено мной» число оставшихся это и есть выборка. Правка, которая сразу на карточке: заголовок
    # материала выпуска с экрана «Дайджест» (текст из формы ОС администратора сначала идёт на подгонку).
    admin, colleague = issue["admin"], issue["colleague"]
    hi = business(issue["a"]["hi"])
    business(issue["a"]["mid"])
    colleague.mark_signal(hi)
    response = admin.patch(f"/api/signals/{hi}/issue-material", json={"title": "Подрядчик получил мерзлотный контракт"})
    assert response.status_code == 200, response.text
    found = _summary(colleague, q="мерзлотный")
    assert (found["matching"], found["unrated"]) == (1, 1)
    assert _summary(colleague, q="мерзлотный", unrated="true")["unrated"] == 1
    filtered = _summary(colleague, unrated="true")
    assert filtered["unrated"] == filtered["matching"] == 2

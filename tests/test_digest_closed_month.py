"""Выпуск закрытого месяца: только просмотр, в том числе его текст (решение владельца, задача 30.09).

Окно ленты (feed_window): текущий месяц, а 1-4 числа по Москве ещё и прошлый; с 5-го 00:00 МСК
прошлый месяц закрыт. Отметки «в дайджест» в закрытом месяце уже запрещены (статьи: 23.09,
карточки радара: #85). Здесь, текст закрытого выпуска: его не меняют ни отзывы коллег, поданные
после закрытия, ни повторная находка карточки радаром (текст, ссылка, дата), ни пересчёт ИИ после
починки тел статей.

Выпуск строится при каждом открытии заново из живых таблиц, снимка нет: заморозка: правило
чтения и записи, а не копия. Часы окна замораживаются подменой feed_window._now; время события
в базе: её now(), поэтому время отзыва тест ставит сам.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json

from psycopg.rows import dict_row

from oiltech_digest import feed_window
from oiltech_digest.db import connection, repository
from tests.digest_user_path_support import SEPT, THEME, Person, add_article, add_signal, msk, utc
from tests.digest_user_path_support import issue  # noqa: F401: фикстура выпуска


def _freeze(monkeypatch, moment: datetime) -> None:
    monkeypatch.setattr(feed_window, "_now", lambda: moment)


def _correct(person: Person, signal_id: int, title: str, thesis: str, *, at: datetime) -> None:
    """Правка заголовка и сути людей (запись правки, как её кладут итог подгонки и правка материала), поданная в
    момент `at`. С ОС v2 отметка администратора текст сразу не кладёт (его подгоняет «Суть и перевод»), а карточку
    выпуска закрытого месяца не меняет ни один путь; здесь проверяется правило чтения: закрытый выпуск берёт только
    правки до закрытия."""
    event_id = repository.record_signal_feedback_event(None, "comment_added", signal_id=signal_id, user_id=person.id,
                                                       corrected_title=title, corrected_thesis=thesis)
    with connection.get_connection() as conn:
        conn.execute("UPDATE signal_feedback_events SET created_at = %s WHERE id = %s", (at, event_id))
        conn.commit()


def _radar_card(person: Person, signal_id: int) -> dict:
    response = person.get("/api/signals", params={"limit": 200, "month": "all"})
    assert response.status_code == 200, response.text
    [card] = [row for row in response.json() if row["id"] == signal_id]
    return card


# ---------------------------------------------------------------------------
#  1. Правки из обратной связи радара
# ---------------------------------------------------------------------------

def test_correction_after_the_close_stays_on_the_radar_but_not_in_the_closed_issue(issue, monkeypatch):
    """Карточка выбрана 03.10 (сентябрь ещё открыт), правка заголовка и сути: 10.10, после закрытия
    сентября (05.10 00:00 МСК). Правка администратора принята: экран радара её показывает.
    Сентябрьский выпуск, прежний: его текст не меняет ничто после закрытия."""
    analyst, admin, card = issue["analyst"], issue["admin"], issue["s"]["sep"]
    _freeze(monkeypatch, msk(2026, 10, 3, 12, 0))
    analyst.mark_signal(card)

    _freeze(monkeypatch, msk(2026, 10, 10, 12, 0))
    _correct(admin, card, "Правка после закрытия", "Суть после закрытия.", at=msk(2026, 10, 10, 12, 0))

    [item] = analyst.issue_items(SEPT)
    assert (item["title"], item["summary"]) == ("Сигнал sep", "Суть сигнала sep.")
    # «Все месяцы», та же карточка тем же текстом: её месяц закрыт.
    [item] = analyst.issue_items("")
    assert (item["title"], item["summary"]) == ("Сигнал sep", "Суть сигнала sep.")

    shown = _radar_card(analyst, card)
    assert (shown["title_ru"], shown["summary"]) == ("Правка после закрытия", "Суть после закрытия.")


def test_closed_issue_keeps_the_last_correction_made_before_the_close(issue, monkeypatch):
    """Правки до закрытия, часть выпуска, как и раньше: последняя из них. 05.10 00:00 МСК: это
    04.10 21:00 UTC; правка в 23:59 МСК 04.10 ещё успевает, правка в 00:00 МСК 05.10: уже нет."""
    analyst, admin, card = issue["analyst"], issue["admin"], issue["s"]["sep"]
    analyst.mark_signal(card)
    _correct(admin, card, "Первая правка", "Первая суть.", at=msk(2026, 9, 29, 12, 0))
    _correct(admin, card, "Правка в последнюю минуту", "Суть в последнюю минуту.", at=msk(2026, 10, 4, 23, 59))

    # До закрытия сентябрьский выпуск ещё правится: в нём последняя правка.
    _freeze(monkeypatch, msk(2026, 10, 4, 23, 59, 59))
    [item] = analyst.issue_items(SEPT)
    assert (item["title"], item["summary"]) == ("Правка в последнюю минуту", "Суть в последнюю минуту.")

    _freeze(monkeypatch, msk(2026, 10, 5, 0, 0))
    _correct(admin, card, "Правка в момент закрытия", "Суть в момент закрытия.", at=msk(2026, 10, 5, 0, 0))
    [item] = analyst.issue_items(SEPT)
    assert (item["title"], item["summary"]) == ("Правка в последнюю минуту", "Суть в последнюю минуту.")
    assert _radar_card(analyst, card)["title_ru"] == "Правка в момент закрытия"


# ---------------------------------------------------------------------------
#  2. Повторная находка карточки радаром
# ---------------------------------------------------------------------------

def _refind(key: str, text: str, *, link: str, score: float = 81) -> int:
    """Карточку радара записали снова тем же ключом (repository.upsert_signal; до 08.11 так её переписывала повторная
    находка прежней цепочки радара): новый текст модели и тема, новая ссылка, пересчёт числа ссылок."""
    signal_id = repository.upsert_signal({
        "signal_key": key, "title": f"{text} (en)", "title_ru": text, "theme": "Цифровизация",
        "summary": f"Суть: {text}.", "thesis": f"Тезис: {text}.", "maturity": "watch", "score": score,
    })
    repository.upsert_signal_evidence(signal_id, {
        "source_url": link, "title": text, "publisher": "rigzone.example", "strength": 0.5,
    })
    repository.refresh_signal_evidence_count(signal_id)
    return signal_id


def _stored(signal_id: int) -> dict:
    with connection.get_connection() as conn:
        return conn.cursor(row_factory=dict_row).execute(
            "SELECT title, title_ru, summary, thesis, theme, score, evidence_count, last_seen_at "
            "FROM signals WHERE id = %s",
            (signal_id,),
        ).fetchone()


def _text(row: dict) -> tuple:
    return row["title"], row["title_ru"], row["summary"], row["thesis"], row["theme"]


def test_refind_after_the_close_adds_the_link_but_keeps_the_card_text(issue, monkeypatch):
    """Ежедневный радар 10.10 снова нашёл сентябрьскую карточку, выбранную в сентябрьский выпуск, с
    другим текстом и темой. Сентябрь закрыт: заголовок, суть, тезис и тема: прежние, их показывают
    и выпуск, и радар. Ссылка, число ссылок, балл и время последней находки обновляются, как раньше."""
    analyst, card = issue["analyst"], issue["s"]["sep"]
    analyst.mark_signal(card)
    _freeze(monkeypatch, msk(2026, 10, 10, 0, 20))

    assert _refind("sep", "Новый текст модели", link="https://radar.example.org/sep-2") == card

    stored = _stored(card)
    assert _text(stored) == ("Сигнал sep", "Сигнал sep", "Суть сигнала sep.", None, THEME)
    assert (float(stored["score"]), stored["evidence_count"]) == (81, 2)
    assert stored["last_seen_at"] > msk(2026, 9, 12, 0, 20)
    shown = _radar_card(analyst, card)
    assert {link["source_url"] for link in shown["evidence"]} == {
        "https://radar.example.org/sep", "https://radar.example.org/sep-2",
    }
    [item] = analyst.issue_items(SEPT)
    assert (item["title"], item["summary"], item["category"]) == ("Сигнал sep", "Суть сигнала sep.", THEME)


def test_refind_after_the_close_rewrites_a_card_nobody_chose_as_before(issue, monkeypatch):
    """Заморозка, только у текста, который есть в закрытом выпуске: карточку закрытого месяца, которую
    никто не выбирал «в дайджест», повторная находка обновляет, как раньше (ревью #88: меньше следа в
    радаре)."""
    card = issue["s"]["sep"]
    issue["colleague"].mark_signal(card, selected=False)  # смотрел и убрал: не в выпуске
    _freeze(monkeypatch, msk(2026, 10, 10, 0, 20))

    assert _refind("sep", "Новый текст модели", link="https://radar.example.org/sep-2") == card
    assert _text(_stored(card)) == (
        "Новый текст модели (en)", "Новый текст модели", "Суть: Новый текст модели.",
        "Тезис: Новый текст модели.", "Цифровизация",
    )


def test_refind_in_an_open_month_rewrites_the_card_text_as_before(issue, monkeypatch):
    """Открытый месяц, как раньше: текст карточки: последний ответ модели. 1-4 октября сентябрь
    ещё открыт, как и октябрь."""
    _freeze(monkeypatch, msk(2026, 10, 4, 0, 20))
    october = add_signal("oct", first_seen=msk(2026, 10, 2, 0, 15))

    for key, card in (("sep", issue["s"]["sep"]), ("oct", october)):
        assert _refind(key, f"Новый текст {key}", link=f"https://radar.example.org/{key}-2") == card
        stored = _stored(card)
        assert _text(stored) == (
            f"Новый текст {key} (en)", f"Новый текст {key}", f"Суть: Новый текст {key}.",
            f"Тезис: Новый текст {key}.", "Цифровизация",
        )
        assert stored["evidence_count"] == 2


# ---------------------------------------------------------------------------
#  3. Ссылка и дата карточки радара в выпуске
# ---------------------------------------------------------------------------

def _new_link(signal_id: int, url: str, *, strength: float, published: datetime | None, found: datetime) -> None:
    """Повторная находка в момент `found` принесла карточке ещё одну ссылку (upsert_signal_evidence)
    и сдвинула время последней находки. Время записи ставим сами: часы базы не заморожены."""
    repository.upsert_signal_evidence(signal_id, {
        "source_url": url, "title": "Та же новость в другом издании", "publisher": "worldoil.example",
        "published_at": published, "strength": strength,
    })
    with connection.get_connection() as conn:
        conn.execute("UPDATE signal_evidence SET created_at = %s WHERE source_url = %s", (found, url))
        conn.execute("UPDATE signals SET last_seen_at = %s WHERE id = %s", (found, signal_id))
        conn.commit()


def _link(item: dict) -> tuple:
    """Что выпуск показывает о ссылке карточки: «Читать далее», издатель, дата."""
    return item["url"], item["source"], item["published_at"]


def test_closed_issue_keeps_the_link_and_date_the_card_had_at_the_close(issue, monkeypatch):
    """«Читать далее», издатель и дата карточки в выпуске: от её лучшей (самой сильной) ссылки. 10.10
    радар принёс сентябрьским карточкам ссылки сильнее прежних: экран радара показывает все, а
    сентябрьский выпуск: ссылку, лучшую на момент закрытия. Дата карточки, у ссылки которой даты
    нет, день поступления на радар («Поступил» на экране). До этой правки выпуск брал время
    последней находки, и каждый прогон радара сдвигал дату, в том числе в закрытом выпуске."""
    analyst, dated = issue["analyst"], issue["s"]["sep"]
    undated = add_signal("undated", first_seen=msk(2026, 9, 20, 12, 0))
    analyst.mark_signal(dated)
    analyst.mark_signal(undated)
    at_close = {
        dated: ("https://radar.example.org/sep", "radar.example.org", "2026-09-11"),
        undated: ("https://radar.example.org/undated", "radar.example.org", "2026-09-20"),
    }
    assert {item["signal_id"]: _link(item) for item in analyst.issue_items(SEPT)} == at_close

    _freeze(monkeypatch, msk(2026, 10, 10, 0, 20))
    _new_link(dated, "https://worldoil.example/sep", strength=0.95, published=utc(2026, 10, 9, 9),
              found=msk(2026, 10, 10, 0, 20))
    _new_link(undated, "https://worldoil.example/undated", strength=0.95, published=None,
              found=msk(2026, 10, 10, 0, 20))

    assert {item["signal_id"]: _link(item) for item in analyst.issue_items(SEPT)} == at_close
    assert {link["source_url"] for link in _radar_card(analyst, dated)["evidence"]} == {
        "https://radar.example.org/sep", "https://worldoil.example/sep",
    }


def test_open_month_issue_takes_the_best_link_found_so_far(issue, monkeypatch):
    """Открытый месяц, как раньше: ссылка карточки в выпуске: самая сильная из найденных. 1-4
    октября сентябрь ещё открыт."""
    analyst, card = issue["analyst"], issue["s"]["sep"]
    analyst.mark_signal(card)
    _freeze(monkeypatch, msk(2026, 10, 4, 0, 20))
    _new_link(card, "https://worldoil.example/sep", strength=0.95, published=utc(2026, 10, 3, 9),
              found=msk(2026, 10, 4, 0, 20))

    [item] = analyst.issue_items(SEPT)
    assert _link(item) == ("https://worldoil.example/sep", "worldoil.example", "2026-10-03")


def test_card_without_a_link_date_is_dated_by_its_moscow_arrival_day(issue):
    """Ревью #88. Карточка без даты ссылки датируется днём поступления на радар: по Москве, как
    «Поступил» на экране и как месяц её выпуска. Сессия базы, в UTC: поступление 20.09 в 00:15 МСК
    там ещё 19.09, и выпуск датировал карточку 19.09."""
    analyst = issue["analyst"]
    night = add_signal("night", first_seen=msk(2026, 9, 20, 0, 15))
    analyst.mark_signal(night)

    [item] = analyst.issue_items(SEPT)
    assert (item["signal_id"], item["published_at"]) == (night, "2026-09-20")


# ---------------------------------------------------------------------------
#  4. Пересчёт ИИ после починки тел статей
# ---------------------------------------------------------------------------

def test_body_repair_does_not_recount_ai_for_articles_of_a_closed_month(issue, monkeypatch, capsys):
    """repair-article-bodies --apply меняет тела статей и по умолчанию ставит пересчёт ИИ заменённых:
    суть заново (тег и балл статьи сняты 08.11). У статьи закрытого месяца это переписало бы закрытый
    выпуск. Тело меняется (выпуск его не показывает), а пересчёт ставится только в окне ленты: архив только на
    просмотр. Кого пропустили, видно в отчёте."""
    from oiltech_digest import cli, network_policy
    from oiltech_digest.ingestion import body_repair

    september = issue["a"]["hi"]
    with connection.get_connection() as conn:
        october = add_article(conn, issue["source"], "oct", published=utc(2026, 10, 6, 9))
        conn.commit()
    replaced = [september, october]
    monkeypatch.setattr(body_repair, "candidate_articles", lambda **kwargs: [{"id": i} for i in replaced])
    monkeypatch.setattr(body_repair, "repair_bodies", lambda articles, **kwargs: {
        "apply": True, "checked": 2, "replaced": 2, "replaced_ids": replaced, "stats": {}, "sample": [],
    })
    monkeypatch.setattr(network_policy, "route_ai_bulk",
                        lambda: network_policy.ExecutionDecision("external-ai-bulk", "external", "openai", "test"))
    _freeze(monkeypatch, msk(2026, 10, 10, 12, 0))

    cli.cmd_repair_article_bodies(argparse.Namespace(
        ids=f"{september},{october}", source_id=None, statuses="", tails=False, all_pages=False, days=60, limit=0, pause=0,
        apply=True, reprocess=True, batch=25, json=True,
    ))

    report = json.loads(capsys.readouterr().out)
    assert report["reprocess_skipped_archive"] == [september]
    with connection.get_connection() as conn:
        queued = [row[0]["article_ids"] for row in conn.execute(
            "SELECT payload_json FROM background_jobs WHERE kind = 'process_articles' ORDER BY id"
        ).fetchall()]
    assert queued == [[october]]


def test_body_repair_recount_skips_the_gate_and_articles_chosen_for_the_issue(issue, monkeypatch, capsys):
    """#134 (заметка 02.11): перерасчёт после починки тел звал гейт и переписывал статьи выпуска. Теперь он идёт тем
    же путём, что пересчёт после полного текста: только суть (решение ленты за «Отбором», тег и балл статьи сняты
    08.11), мимо выбранного «в дайджест» и черновика выпуска."""
    from oiltech_digest import cli, network_policy
    from oiltech_digest.db import marks
    from oiltech_digest.ingestion import body_repair

    with connection.get_connection() as conn:
        plain = add_article(conn, issue["source"], "oct-plain", published=utc(2026, 10, 6, 9))
        chosen = add_article(conn, issue["source"], "oct-chosen", published=utc(2026, 10, 7, 9))
        conn.commit()
    marks.set_article_mark(chosen, status="digest")
    replaced = [plain, chosen]
    monkeypatch.setattr(body_repair, "candidate_articles", lambda **kwargs: [{"id": i} for i in replaced])
    monkeypatch.setattr(body_repair, "repair_bodies", lambda articles, **kwargs: {
        "apply": True, "checked": 2, "replaced": 2, "replaced_ids": replaced, "stats": {}, "sample": [],
    })
    monkeypatch.setattr(network_policy, "route_ai_bulk",
                        lambda: network_policy.ExecutionDecision("external-ai-bulk", "external", "openai", "test"))
    _freeze(monkeypatch, msk(2026, 10, 10, 12, 0))

    cli.cmd_repair_article_bodies(argparse.Namespace(
        ids=f"{plain},{chosen}", source_id=None, statuses="", tails=False, all_pages=False, days=60, limit=0, pause=0,
        apply=True, reprocess=True, batch=25, json=True,
    ))

    report = json.loads(capsys.readouterr().out)
    assert report["reprocess_left_out"] == [chosen]
    with connection.get_connection() as conn:
        queued = [(row[0]["article_ids"], row[0].get("only")) for row in conn.execute(
            "SELECT payload_json FROM background_jobs WHERE kind = 'process_articles' ORDER BY id"
        ).fetchall()]
    assert queued == [([plain], ["summary"])]

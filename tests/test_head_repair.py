"""Починка начала текста собранных статей: меню и контакты в начале уходят, пишется ровно согласованный план.

Страницы синтетические: настоящий HTML сайтов в репо не кладём."""

from datetime import datetime, timedelta, timezone

import pytest

from oiltech_digest.ingestion import head_repair

TITLE = "Operator completes the pilot of the new completion system"
BODY = (
    "The operator completed a pilot of the new completion system on three wells and confirmed the expected rates.",
    "Engineers compared the results with the previous equipment and reported a quarter less downtime per well.",
    "The next stage is planned for the spring, when the contractor will deliver two more sets to the field.",
)
MENU = "Products and Services Unconventional Completion Technology Dissolvable Plugs Intelligent Pressure Control"
STORED = MENU + " " + " ".join(BODY)
CONTACTS = "Mark Example mark@example.com +1 630 881 6885\n\nHla Sample hla@example.com +65 8533 8860"
PAGE = (f'<html><body><div class="header"><ul class="menu"><li><a href="/p">{MENU}</a></li></ul></div>'
        f'<div class="newsdel"><h1>{TITLE}</h1><div class="txt">' + "".join(f"<p>{item}</p>" for item in BODY)
        + "</div></div></body></html>").encode()


def _article(**fields) -> dict:
    return {"id": 7355556, "source_id": 23042, "source_name": "Vertechs", "title": TITLE,
            "url": "https://site.example/news-detail/pilot", "raw_text": STORED, "text_tail": None,
            "collected_at": datetime(2026, 11, 25, 6, 23, tzinfo=timezone.utc), **fields}


def _plan(*articles, page=PAGE):
    return head_repair.repair_heads(list(articles), fetch_fn=lambda url: page, pause_seconds=0)


def test_menu_at_the_start_is_replaced_by_the_new_extraction_of_the_page():
    result = _plan(_article())

    assert result["stats"] == {"change:start without page chrome": 1}
    item = result["changes"][0]
    assert (item["article_id"], item["how"]) == (7355556, "page")
    assert item["new_text"].startswith(BODY[0]) and MENU not in item["new_text"]
    assert item["old_hash"] == head_repair.text_hash(STORED)


def test_contacts_at_the_start_are_cut_from_the_stored_text_without_the_page():
    stored = CONTACTS + "\n\n" + "\n\n".join(BODY)
    result = head_repair.repair_heads([_article(raw_text=stored)], pause_seconds=0,
                                      fetch_fn=lambda url: pytest.fail(f"срез контактов качает {url}"))

    assert [(item["how"], item["new_text"]) for item in result["changes"]] == [("contacts", "\n\n".join(BODY))]


@pytest.mark.parametrize(("fields", "page", "reason"), [
    ({}, b"", "page not downloaded"),
    ({"raw_text": "\n\n".join(BODY)}, PAGE, "same start"),
    ({}, PAGE.replace(b"three wells", b"five wells"), "page text differs from stored"),
    ({"title": "Refinery announces quarterly dividend payment to shareholders"}, PAGE, "new text does not match title"),
])
def test_start_that_cannot_be_proven_is_reported_not_changed(fields, page, reason):
    result = _plan(_article(**fields), page=page)

    assert result["changed"] == 0
    assert [item["reason"] for item in result["skipped"]] == [reason]


def test_text_cut_into_the_tail_still_counts_as_stored():
    # Хвост, отрезанный при записи, тоже текст страницы: сверяется сохранённый текст вместе с ним.
    stored, tail = STORED[:-60], STORED[-60:]

    assert _plan(_article(raw_text=stored, text_tail=tail))["changed"] == 1


def test_plan_that_is_not_a_dry_run_is_refused(tmp_path):
    for text in ("{}", '{"changes": [{"article_id": 1}]}', "не json"):
        path = tmp_path / "plan.json"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match="не план repair-article-heads"):
            head_repair.load_plan(path)


def test_paid_recount_goes_only_to_written_articles_of_the_last_days():
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    changes = [{"article_id": 1, "collected_at": (now - timedelta(days=3)).isoformat()},
               {"article_id": 2, "collected_at": (now - timedelta(days=30)).isoformat()},
               {"article_id": 3, "collected_at": (now - timedelta(days=1)).isoformat()}]

    assert head_repair.recent_ids(changes, [1, 2], 14, now=now) == [1]
    assert head_repair.recent_ids(changes, [1, 2, 3], 0, now=now) == []


def _stored(article_id: int):
    from oiltech_digest.db import repository

    with repository.get_connection() as conn:
        return conn.execute("SELECT raw_text, body_hash FROM articles WHERE id = %s", (article_id,)).fetchone()


def test_dry_run_writes_nothing_and_apply_writes_exactly_the_saved_plan(isolated_db, monkeypatch, capsys, tmp_path):
    from oiltech_digest import cli
    from oiltech_digest.db import repository
    from oiltech_digest.ingestion import http_client, normalize

    with repository.get_connection() as conn:
        source = conn.execute(
            "INSERT INTO sources (name, source_type, url, enabled, parse_strategy) "
            "VALUES ('Vertechs', 'manual', 'https://site.example', TRUE, 'request') RETURNING id").fetchone()[0]
        ids = [conn.execute(
            "INSERT INTO articles (source_id, title, url, collected_at, raw_text, language) "
            "VALUES (%s, %s, %s, now(), %s, 'en') RETURNING id",
            (source, TITLE, f"https://site.example/news-detail/pilot-{n}", STORED)).fetchone()[0] for n in (1, 2)]
        conn.commit()
    monkeypatch.setattr(http_client, "fetch", lambda url: PAGE)
    plan = tmp_path / "plan.json"

    cli.main(["repair-article-heads", "--source-id", str(source), "--pause", "0", "--save-plan", str(plan)])
    dry = capsys.readouterr().out

    assert "в плане=2" in dry and "сухой прогон" in dry
    assert [_stored(article_id)[0] for article_id in ids] == [STORED, STORED], "сухой прогон ничего не пишет"

    # Вторую статью поменяли после сухого прогона: её текст план не затирает, нужно новое согласование.
    with repository.get_connection() as conn:
        conn.execute("UPDATE articles SET raw_text = 'поправлено руками' WHERE id = %s", (ids[1],))
        conn.commit()
    monkeypatch.setattr(http_client, "fetch", lambda url: pytest.fail(f"запись плана качает {url}"))
    cli.main(["repair-article-heads", "--apply", str(plan), "--reprocess-days", "0"])
    out = capsys.readouterr().out

    assert "записано=1" in out and f"не записано, текст после сухого прогона поменяли (новое согласование): {ids[1]}" in out
    text, body_hash = _stored(ids[0])
    assert text.startswith(BODY[0]) and MENU not in text
    assert body_hash == normalize.compute_body_hash(text)
    assert _stored(ids[1])[0] == "поправлено руками"

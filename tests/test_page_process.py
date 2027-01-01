"""Разбор страницы в отдельном процессе: тот же ответ, что у общего разбора, предел по времени и пустое окружение."""

from __future__ import annotations

from datetime import datetime, timezone
import os
import time

import pytest

from oiltech_digest.ingestion import page_process, request_parser, verdicts
from tests.mac_collector_support import FIRST, SECOND, SITE, add_source, feed, program, sql, story

SOURCE = {"id": 7, "category": "Международные", "listing_selector": ".card", "article_link_selector": "a",
          "article_date_selector": ".day", "collect_since": datetime(2026, 12, 1, tzinfo=timezone.utc)}
LISTING = feed(SECOND, FIRST).encode()
# Разметка, на которой разбор растёт с квадратом длины: страница в 400 КБ заняла бы процесс на минуты.
HOSTILE = (f"<html><body><div class='card'><a href='{SITE}/x'>" + "&lt;" * 100_000 + "</a></div></body></html>").encode()


def test_child_reads_the_page_as_the_common_parser_does():
    links = page_process.candidate_links(SOURCE, f"{SITE}/latest", LISTING, 15)
    assert links == request_parser.extract_candidate_links(SOURCE, f"{SITE}/latest", LISTING, limit=15) and len(links) == 2

    page = story(SECOND[1]).encode()
    got, usual = (read(*args) for read, args in ((page_process.article, (SOURCE, links[0], page, None)),
                                                 (request_parser.article_from_page, (links[0], SOURCE, page, None))))
    assert got == usual and got.article["published_at"] == datetime(2026, 12, 29, tzinfo=timezone.utc)


def test_article_without_text_keeps_its_reason():
    link = request_parser.CandidateLink(f"{SITE}/a", "Operator Completes the First Autonomous Well", 0)
    assert page_process.article(SOURCE, link, b"<html><body>Subscribe</body></html>", None).failure == verdicts.TOO_SHORT


def test_page_that_takes_too_long_is_dropped(monkeypatch):
    monkeypatch.setattr(page_process, "SECONDS", 2)
    began = time.monotonic()
    with pytest.raises(page_process.Unreadable, match="не разобралась за 2 с"):
        page_process.candidate_links(SOURCE, f"{SITE}/latest", HOSTILE, 15)
    assert time.monotonic() - began < 5
    assert page_process.candidate_links(SOURCE, f"{SITE}/latest", LISTING, 15)  # следующая страница разбирается как обычно


def test_child_gets_no_secrets(monkeypatch):
    seen = {}
    run = page_process.subprocess.run
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setattr(page_process.subprocess, "run", lambda *args, **options: seen.update(options) or run(*args, **options))
    page_process.candidate_links(SOURCE, f"{SITE}/latest", LISTING, 15)
    assert set(seen["env"]) == {"PATH", "PYTHONIOENCODING"} and "DATABASE_URL" not in seen["env"] and os.environ["OPENAI_API_KEY"]


def test_second_page_at_the_same_time_is_refused():
    page_process._busy.acquire()
    try:
        with pytest.raises(page_process.Busy):
            page_process.candidate_links(SOURCE, f"{SITE}/latest", LISTING, 15)
    finally:
        page_process._busy.release()


def test_hostile_page_does_not_break_the_pass(isolated_db, monkeypatch):
    monkeypatch.setattr(page_process, "SECONDS", 2)
    mac, source_id, other = program(), add_source(), add_source("Компания", site="https://company.example")
    plan = mac.plan()

    answer = mac.listing(plan["pass_id"], source_id, HOSTILE)

    assert answer.json() == {"articles": [], "stop": False, "trouble": "страница не разобралась"}
    assert mac.listing(plan["pass_id"], other, feed(FIRST, site="https://company.example")).json()["articles"]
    assert sql("SELECT listing FROM mac_collector_feeds ORDER BY source_id") == [("unreadable",), ("ok",)]

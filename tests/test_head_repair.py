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
    assert item["cut_start"].startswith(MENU[:60]) and item["cut_start_chars"] == len(MENU) + 1
    assert (item["cut_end_chars"], item["flags"]) == (0, []), "срезано одно меню"


def test_contacts_at_the_start_are_cut_from_the_stored_text_without_the_page():
    stored = CONTACTS + "\n\n" + "\n\n".join(BODY)
    result = head_repair.repair_heads([_article(raw_text=stored)], pause_seconds=0,
                                      fetch_fn=lambda url: pytest.fail(f"срез контактов качает {url}"))

    assert [(item["how"], item["new_text"]) for item in result["changes"]] == [("contacts", "\n\n".join(BODY))]


def test_contacts_cut_keeps_the_tail_cut_at_collection():
    # Отрезанный при записи хвост остаётся в тексте плана: запись срежет его заново тем же правилом повторов.
    stored = CONTACTS + "\n\n" + "\n\n".join(BODY)
    tail = "\n\nAbout the company: a supplier of completion tools for oil and gas operators worldwide."
    result = head_repair.repair_heads([_article(raw_text=stored, text_tail=tail)], pause_seconds=0,
                                      fetch_fn=lambda url: pytest.fail(f"срез контактов качает {url}"))

    assert result["changes"][0]["new_text"] == "\n\n".join(BODY) + tail


def test_changed_figure_on_the_page_keeps_the_article_out_of_the_plan():
    # Сайт поправил цифру после сбора: буквы те же, а текст уже другой, и в план он не идёт.
    stored = MENU + " " + " ".join(BODY) + " Investment reached 5 billion roubles."
    page = PAGE.replace(b"</div></div></body>", b"<p>Investment reached 8 billion roubles.</p></div></div></body>")

    result = _plan(_article(raw_text=stored), page=page)

    assert [item["reason"] for item in result["skipped"]] == ["page text differs from stored"]


def test_text_cut_at_the_end_is_shown_and_flagged_for_a_look():
    stored = MENU + " " + "\n\n".join(BODY) + "\n\nThe operator will publish the full results of the pilot next month."

    item = _plan(_article(raw_text=stored))["changes"][0]

    assert item["cut_end_chars"] > 0 and "full results of the pilot" in item["cut_end"]
    assert item["flags"] == ["text cut at end"]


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

    # Повтор записи того же плана (после сбоя): записанное второй раз не пишется и в «не записано» не идёт.
    cli.main(["repair-article-heads", "--apply", str(plan), "--reprocess-days", "0"])
    again = capsys.readouterr().out
    assert "записано=0 уже записано раньше=1" in again


def test_paid_recount_window_is_at_most_two_weeks(tmp_path):
    from oiltech_digest import cli

    with pytest.raises(SystemExit, match="платный перерасчёт только за две недели"):
        cli.main(["repair-article-heads", "--apply", str(tmp_path / "plan.json"), "--reprocess-days", "30"])


def test_short_chinese_last_line_stays_with_the_article_when_the_page_chrome_goes():
    # Sinopec: последняя строка статьи короче порога куска, и починка срезала её вместе с подвалом; такие статьи из плана
    # исключали руками. Короткое китайское предложение это текст статьи, срезается один подвал. Текст выдуманный.
    title, last, footer = "新型钻头耐磨试验顺利完成", "相关单位负责人参加了评审。", "联系我们 版权所有"
    body = (
        "本报讯 某研究院近日在实验室完成了一套新型钻头的耐磨试验，连续运行三百小时后磨损量低于设计指标，试验结果得到专家组认可。",
        "研究团队对比了五种材料配方，最终选用陶瓷复合涂层，并在模拟井下高温高压环境中反复验证，各项性能参数保持稳定。",
        "下一阶段，研究院计划在两个区块开展现场试用，同步收集钻速和寿命数据，为后续批量生产和推广应用提供依据。",
        "项目负责人表示，新型钻头有望缩短单井作业周期，降低更换频次，预计可为合作单位节约可观的作业成本。",
    )
    menu = "首页 关于我们 新闻动态"
    page = (f'<html><body><div class="header"><ul class="menu"><li><a href="/m">{menu}</a></li></ul></div>'
            f'<div class="newsdel"><h1>{title}</h1><div class="txt">' + "".join(f"<p>{item}</p>" for item in (*body, last))
            + f'</div></div><div class="footer"><p>{footer}</p></div></body></html>').encode()
    stored = " ".join((menu, title, *body, last, footer))

    item = _plan(_article(title=title, raw_text=stored), page=page)["changes"][0]

    assert item["new_text"].endswith(last), item["new_text"][-60:]
    assert last not in item["cut_end"] and item["flags"] == []

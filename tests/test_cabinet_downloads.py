"""Выпуски закрытых месяцев в кабинете и одноразовые ссылки скачивания: 5 минут, один раз, только своему человеку,
вложение с разрешением для веб-версии Telegram.

Часы окна ленты заморожены на 29.09 12:00 МСК (фикстура issue): август закрыт, сентябрь открыт. Сборку PDF подменяем:
её проверяют тесты выпуска."""

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import admission, api, cabinet_config, config
from oiltech_digest.db import repository
from oiltech_digest.processing import digest as digest_module
from tests.digest_user_path_support import issue  # noqa: F401: фикстура
from tests.test_admission import _sql


@pytest.fixture()
def august(issue, monkeypatch):
    """В закрытом августе выпуск: статья месяца отмечена «в дайджест» (до закрытия). Люди допущены, как все, кто вошёл."""
    for name in ("colleague", "analyst"):
        admission.admit(issue[name].id)
    _sql("INSERT INTO article_marks (article_id, status) VALUES (%s, 'digest')", (issue["a"]["aug"],))
    monkeypatch.setattr(digest_module, "render_digest_preview_pdf", lambda content, fresh=False: b"%PDF-issue")
    return issue


def _link(person, month="2026-08"):
    return person.post("/api/downloads", json={"kind": "issue_pdf", "ref": month})


def _anonymous():
    return TestClient(api.app)


def test_issues_tab_lists_closed_months_with_an_issue(august):
    body = august["colleague"].get("/api/cabinet/issues").json()
    assert [(item["month"], item["materials"]) for item in body["issues"]] == [("2026-08", 1)]


def test_link_gives_the_pdf_once_as_an_attachment_for_telegram(august):
    link = _link(august["colleague"]).json()
    assert link["file_name"] == "oiltech-digest-2026-08.pdf"
    assert link["expires_in"] == cabinet_config.DOWNLOAD_LINK_SECONDS == 300
    response = _anonymous().get(link["url"])
    assert response.status_code == 200 and response.content == b"%PDF-issue"
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].startswith('attachment; filename="oiltech-digest-2026-08.pdf"')
    assert response.headers["access-control-allow-origin"] == "https://web.telegram.org"
    assert response.headers["cache-control"] == "no-store"
    assert _anonymous().get(link["url"]).status_code == 410


def test_expired_link_is_refused(august):
    link = _link(august["colleague"]).json()
    _sql("UPDATE download_links SET expires_at = now() - interval '1 second'")
    assert _anonymous().get(link["url"]).status_code == 410


def test_someone_elses_session_cannot_use_the_link_and_does_not_spend_it(august):
    link = _link(august["colleague"]).json()
    stranger = _anonymous()
    stranger.cookies.set(config.AUTH_COOKIE_NAME, repository.create_user_session(august["analyst"].id))
    assert stranger.get(link["url"]).status_code == 403
    owner = _anonymous()
    owner.cookies.set(config.AUTH_COOKIE_NAME, repository.create_user_session(august["colleague"].id))
    assert owner.get(link["url"]).status_code == 200


@pytest.mark.parametrize("path", ["/api/downloads/" + "x" * 43, "/api/downloads/short", "/api/downloads/..%2F..%2Fetc"])
def test_unknown_and_malformed_links_are_404(august, path):
    assert _anonymous().get(path).status_code == 404


@pytest.mark.parametrize("month", ["2026-09", "2026-07", "../../etc", "2026-8"])
def test_open_month_and_months_without_an_issue_give_no_link(august, month):
    assert _link(august["colleague"], month).status_code == 404


def test_failed_build_keeps_the_link_for_a_retry(august, monkeypatch):
    link = _link(august["colleague"]).json()

    def busy(content, fresh=False):
        raise RuntimeError("PDF сейчас собирается. Повторите через минуту.")

    monkeypatch.setattr(digest_module, "render_digest_preview_pdf", busy)
    response = _anonymous().get(link["url"])
    assert response.status_code == 503 and "Повторите" in response.json()["detail"]
    monkeypatch.setattr(digest_module, "render_digest_preview_pdf", lambda content, fresh=False: b"%PDF-issue")
    assert _anonymous().get(link["url"]).status_code == 200


def test_links_per_hour_are_capped(august, monkeypatch):
    monkeypatch.setattr(cabinet_config, "DOWNLOAD_LINKS_PER_HOUR", 2)
    assert _link(august["colleague"]).status_code == 200
    assert _link(august["colleague"]).status_code == 200
    refused = _link(august["colleague"])
    assert refused.status_code == 429 and refused.headers["Retry-After"]


def test_download_is_an_interest_event(august):
    _link(august["colleague"], ).json()
    assert _sql("SELECT kind, user_id FROM interest_events") == [("file_download", august["colleague"].id)]


def test_link_needs_a_session():
    assert _anonymous().post("/api/downloads", json={"kind": "issue_pdf", "ref": "2026-08"}).status_code == 401

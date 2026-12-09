"""Материалы в кабинете: форма тем же путём, что у бота, «Мои материалы» с путём, администратору все.

Шов: API ядра на изолированной базе. Учётки входят по-настоящему (кука сайта), бот шлёт материал токеном воркера."""

import json

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import admission, api, cabinet_config, config
from oiltech_digest.db import repository
from tests.test_admission import _sql

PASSWORD = "Kx7#pLm2qRt9"
WORKER = {"Authorization": "Bearer worker-token"}


def _person(email, role="user"):
    user = repository.create_user(email, PASSWORD, role)
    admission.admit(int(user["id"]))
    client = TestClient(api.app)
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    return client, user


@pytest.fixture()
def people(isolated_db, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(config, "EXTERNAL_WORKER_TOKEN_HASH", api._sha256_hex("worker-token"))
    member = _person("member@example.test")
    other = _person("other@example.test")
    admin = _person("chief@example.test", "admin")
    return {"member": member, "other": other, "admin": admin}


def _form(**changes):
    material = {"kind": "link", "url": "https://news.example.org/contract", "title": "Подрядчик по ГРП на 2027 год",
                "description": "Итог тендера объявлен на совещании: три года, объём вырос на 20 %.",
                "companies": ["Татнефть"], "verdict": "approved", "verdict_comment": "по делу"}
    material.update(changes)
    return material


def _submit(client, material, *, file=None, key=None):
    data = {"material": json.dumps(material, ensure_ascii=False)}
    if key:
        data["client_key"] = key
    return client.post("/api/materials", data=data, files={"file": file} if file else None)


def _mine(client, **params):
    response = client.get("/api/materials/mine", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_cabinet_material_goes_the_bot_way_into_a_signal_with_the_authors_rating(people):
    client, user = people["member"]
    response = _submit(client, _form(), key="form-0001")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] is True and body["material"]["verdict"] == "approved"
    row = _sql("SELECT origin, user_id, tg_chat_id, signal_id FROM colleague_materials")[0]
    assert row[:3] == ("cabinet", user["id"], None) and row[3]
    signal = _sql("SELECT origin, selector FROM signals WHERE id = %s", (row[3],))[0]
    assert signal == ("material", "otbor")
    # Оценка автора блоком без учётки, как у бота: в эталон правил и в действия «Интереса» не идёт.
    block = _sql("SELECT verdict, user_id, author FROM signal_feedback_events WHERE signal_id = %s", (row[3],))
    assert block == [("approved", None, "коллега")]
    # Свой материал «Не оценено мной» считает оценённым.
    unrated = client.get("/api/signals/summary", params={"showcase": "business", "month": "all"}).json()["unrated"]
    queue = client.get("/api/signals", params={"showcase": "business", "month": "all", "unrated": "true"}).json()
    assert row[3] not in [card["id"] for card in queue] and unrated == len(queue)


def test_authors_rating_follows_the_account_and_the_snapshot_has_no_email(people):
    # Подпись оценки автора берётся по учётке материала при показе: имя, вписанное позже, ложится и на старую оценку;
    # в снимке подписи (карточка в группе, «Ход решения») почты нет.
    from tests.os_journal_support import card

    client, _ = people["member"]
    assert _submit(client, _form(), key="form-4000").status_code == 200
    signal_id = _sql("SELECT signal_id FROM colleague_materials")[0][0]
    card(signal_id)
    admin, _ = people["admin"]
    other, _ = people["other"]

    def block(person):
        rows = person.get("/api/signals", params={"showcase": "business", "month": "all", "limit": 50}).json()
        [found] = [row for row in rows if row["id"] == signal_id]
        return found["feedback_blocks"][0]

    assert (block(admin)["author"], block(admin)["author_email"]) == ("member@example.test", "member@example.test")
    assert client.put("/api/profile", json={"display_name": "Анна"}).status_code == 200
    assert (block(admin)["author"], block(admin)["author_email"]) == ("Анна", "member@example.test")
    assert block(other)["author"] == "Анна" and "author_email" not in block(other)
    assert _sql("SELECT tg_author FROM colleague_materials")[0][0] == "коллега"


def test_repeat_of_the_form_returns_the_same_material(people):
    client, _ = people["member"]
    first = _submit(client, _form(), key="form-0002").json()
    again = _submit(client, _form(title="Повтор той же формы"), key="form-0002").json()
    assert again["created"] is False and again["material"]["id"] == first["material"]["id"]
    assert _sql("SELECT count(*) FROM colleague_materials")[0][0] == 1


@pytest.mark.parametrize("material, file, word", [
    (_form(title="ГРП"), None, "Заголовок"),
    (_form(verdict="maybe"), None, "шкалы"),
    (_form(kind="file", url=None), None, "Приложите файл"),
    (_form(kind="file", url=None), ("отчёт.pdf", b"MZ\x90\x00 not a pdf", "application/pdf"), "Файл"),
    (_form(kind="file", url=None), ("run.exe", b"MZ\x90\x00", "application/octet-stream"), "Файл"),
    (_form(), ("отчёт.pdf", b"%PDF-1.4", "application/pdf"), "только к материалу"),
])
def test_wrong_form_is_refused_with_a_reason(people, material, file, word):
    client, _ = people["member"]
    response = _submit(client, material, file=file)
    assert response.status_code == 422 and word in response.json()["detail"]
    assert _sql("SELECT count(*) FROM colleague_materials")[0][0] == 0


def test_repeat_of_the_form_does_not_write_the_file_again(people, tmp_path):
    client, _ = people["member"]
    file = ("отчёт.pdf", b"%PDF-1.4 first", "application/pdf")
    assert _submit(client, _form(kind="file", url=None), file=file, key="form-0003").status_code == 200
    other = ("отчёт.pdf", b"%PDF-1.4 second copy", "application/pdf")
    assert _submit(client, _form(kind="file", url=None), file=other, key="form-0003").status_code == 200
    assert len(list((tmp_path / "colleague_materials").iterdir())) == 1


def test_materials_of_one_account_stop_at_the_hourly_limit(people, monkeypatch):
    monkeypatch.setattr(cabinet_config, "CABINET_MATERIALS_PER_HOUR", 2)
    client, _ = people["member"]
    for number in range(2):
        assert _submit(client, _form(), key=f"form-10{number}0").status_code == 200
    refused = _submit(client, _form(), key="form-1020")
    assert refused.status_code == 429 and refused.headers.get("Retry-After")
    # Повтор уже отправленной формы не упирается в лимит: прежний материал.
    assert _submit(client, _form(), key="form-1000").json()["created"] is False
    other, _ = people["other"]
    assert _submit(other, _form(), key="form-2000").status_code == 200


def test_two_forms_at_once_do_not_pass_the_hourly_limit_together(people, monkeypatch):
    # Подсчёт и запись идут под замком учётки: две формы одновременно у предела не проходят обе. Пауза после подсчёта
    # делает гонку верной, без замка оба подсчёта видели бы ноль.
    import threading
    import time

    from oiltech_digest import cabinet_materials

    monkeypatch.setattr(cabinet_config, "CABINET_MATERIALS_PER_HOUR", 1)
    counted = cabinet_materials._check_quota

    def slow(cur, user_id, size):
        counted(cur, user_id, size)
        time.sleep(0.3)

    monkeypatch.setattr(cabinet_materials, "_check_quota", slow)
    _, user = people["member"]
    barrier, outcomes = threading.Barrier(2), []

    def send(key):
        barrier.wait()
        try:
            cabinet_materials.submit(user, _form(), client_key=key)
            outcomes.append("ok")
        except cabinet_materials.TooMany:
            outcomes.append("limit")

    threads = [threading.Thread(target=send, args=(f"form-30{number}0",)) for number in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)
    assert sorted(outcomes) == ["limit", "ok"]


def test_materials_of_one_account_stop_at_the_daily_limit(people, monkeypatch):
    monkeypatch.setattr(cabinet_config, "CABINET_MATERIALS_PER_DAY", 2)
    client, _ = people["member"]
    for number in range(2):
        assert _submit(client, _form(), key=f"form-50{number}0").status_code == 200
    refused = _submit(client, _form(), key="form-5020")
    assert refused.status_code == 429 and "Суточный предел" in refused.json()["detail"]


def _from_bot(message_id, tg_user_id=9001, *, file=None, **changes):
    """Материал, как его шлёт бот материалов (токен воркера)."""
    material = {"kind": "file" if file else "event", "title": "Событие из бота от связанного номера",
                "description": "Описание события, присланного ботом после связки.", "companies": [],
                "verdict": "watch_later", "tg_chat_id": -100, "tg_message_id": message_id, "tg_user_id": tg_user_id,
                "tg_author": "Иван"}
    material.update(changes)
    return TestClient(api.app).post(
        "/api/external-worker/materials", headers=WORKER, files={"file": file} if file else None,
        data={"worker_id": "nl-tg-bot-1", "material": json.dumps(material, ensure_ascii=False)})


def test_bot_materials_of_a_linked_number_share_the_accounts_limits_with_the_cabinet(people, monkeypatch, tmp_path):
    # Бот в личке принимает материалы любой связанной учётки: у них те же потолки учётки, что у формы кабинета, общим
    # счётом; сверх потолка материал не пишется, и файл на диск не ложится.
    monkeypatch.setattr(cabinet_config, "CABINET_MATERIALS_PER_HOUR", 2)
    client, user = people["member"]
    _sql("INSERT INTO telegram_links (user_id, tg_user_id) VALUES (%s, 9001)", (user["id"],))
    assert _submit(client, _form(), key="form-6000").status_code == 200
    assert _from_bot(11).status_code == 200
    files_before = sorted(path.name for path in tmp_path.rglob("*") if path.is_file())
    refused = _from_bot(12, file=("doc.pdf", b"%PDF-1.4 over the limit", "application/pdf"))
    assert refused.status_code == 429 and refused.headers.get("Retry-After"), refused.text
    assert "в час" in refused.json()["detail"]
    assert _sql("SELECT count(*) FROM colleague_materials WHERE tg_message_id = 12")[0][0] == 0
    assert sorted(path.name for path in tmp_path.rglob("*") if path.is_file()) == files_before
    # Повтор уже принятой отправки бота у предела отвечает прежним материалом, а не отказом.
    again = _from_bot(11)
    assert again.status_code == 200 and again.json()["created"] is False
    # Форма кабинета упирается в тот же счёт.
    assert _submit(client, _form(), key="form-6010").status_code == 429
    # Номер без связки потолков учётки не имеет: такому бот отказывает раньше, ядро пишет как прежде.
    assert _from_bot(13, tg_user_id=9002).status_code == 200


def test_daily_file_volume_of_one_account_is_capped(people, monkeypatch):
    monkeypatch.setattr(cabinet_config, "CABINET_MATERIAL_MB_PER_DAY", 1)
    client, _ = people["member"]
    big = ("отчёт.pdf", b"%PDF-1.4" + b"x" * 700_000, "application/pdf")
    assert _submit(client, _form(kind="file", url=None), file=big, key="form-3000").status_code == 200
    again = ("отчёт2.pdf", b"%PDF-1.4" + b"y" * 700_000, "application/pdf")
    assert _submit(client, _form(kind="file", url=None), file=again, key="form-3001").status_code == 429


def test_material_is_kept_when_its_signal_fails(people, monkeypatch):
    def broken(row):
        raise RuntimeError("сигнал не завёлся")

    monkeypatch.setattr("oiltech_digest.material_signals.to_signal", broken)
    client, _ = people["member"]
    response = _submit(client, _form(), key="form-4000")
    assert response.status_code == 200 and response.json()["created"] is True
    assert _sql("SELECT count(*) FROM colleague_materials")[0][0] == 1


def test_material_file_is_served_with_the_servers_type_not_the_uploaders_name(people):
    client, _ = people["member"]
    body = b"RIFF\x00\x00\x00\x00WEBPVP8 x=1;alert(1)"
    response = _submit(client, _form(kind="file", url=None), key="form-5000",
                       file=("data:text/javascript,a.webp", body, "image/webp"))
    assert response.status_code == 200, response.text
    material_id = response.json()["material"]["id"]
    served = client.get(f"/api/materials/{material_id}/file")
    assert served.status_code == 200
    assert served.headers["content-type"] == "image/webp"
    disposition = served.headers["content-disposition"]
    assert disposition.startswith("attachment") and disposition.endswith(".webp") and "/" not in disposition


def test_file_material_is_stored_under_a_generated_name(people, tmp_path):
    client, _ = people["member"]
    response = _submit(client, _form(kind="file", url=None), file=("../../Отчёт.PDF", b"%PDF-1.4 x", "application/pdf"))
    assert response.status_code == 200, response.text
    path = _sql("SELECT file_path FROM colleague_materials")[0][0]
    assert path.startswith(str(tmp_path / "colleague_materials")) and path.endswith(".pdf") and ".." not in path


def test_file_over_the_limit_is_refused(people, monkeypatch):
    monkeypatch.setattr(config, "TG_MATERIALS_MAX_FILE_BYTES", 16)
    client, _ = people["member"]
    response = _submit(client, _form(kind="file", url=None), file=("a.pdf", b"%PDF-1.4" + b"x" * 20, "application/pdf"))
    assert response.status_code == 422 and "МБ" in response.json()["detail"]


def test_form_needs_a_session():
    response = TestClient(api.app).post("/api/materials", data={"material": "{}"})
    assert response.status_code == 401


def test_my_materials_show_mine_and_bot_materials_of_my_linked_number_only(people):
    client, user = people["member"]
    other_client, _ = people["other"]
    _submit(client, _form(), key="mine-0001")
    _submit(other_client, _form(title="Материал другого коллеги"), key="other-001")
    _sql("INSERT INTO telegram_links (user_id, tg_user_id) VALUES (%s, 9001)", (user["id"],))
    bot = TestClient(api.app).post(
        "/api/external-worker/materials", headers=WORKER,
        data={"worker_id": "nl-tg-bot-1", "material": json.dumps({
            "kind": "event", "title": "Событие из бота от связанного номера",
            "description": "Описание события, присланного ботом после связки.", "companies": [],
            "verdict": "watch_later", "tg_chat_id": -100, "tg_message_id": 5, "tg_user_id": 9001,
            "tg_author": "Иван"}, ensure_ascii=False)})
    assert bot.status_code == 200, bot.text
    mine = _mine(client)
    assert {row["title"] for row in mine["materials"]} == {"Подрядчик по ГРП на 2027 год",
                                                           "Событие из бота от связанного номера"}
    assert {row["origin"] for row in mine["materials"]} == {"cabinet", "bot"}
    assert mine["total"] == 2 and len(mine["verdicts"]) == 9


def test_all_materials_only_for_the_admin(people):
    client, _ = people["member"]
    other_client, _ = people["other"]
    _submit(client, _form(), key="mine-0002")
    _submit(other_client, _form(title="Материал другого коллеги"), key="other-002")
    assert client.get("/api/materials/mine", params={"scope": "all"}).status_code == 403
    admin_client, _ = people["admin"]
    assert _mine(admin_client, scope="all")["total"] == 2


def test_path_follows_otbor_signal_and_issue(people):
    client, _ = people["member"]
    _submit(client, _form(), key="path-0001")

    def steps():
        return [(step["step"], step["state"]) for step in _mine(client)["materials"][0]["path"]]

    assert steps() == [("sent", "done"), ("otbor", "waiting")]
    signal_id = _sql("SELECT signal_id FROM colleague_materials")[0][0]
    _sql("UPDATE signals SET otbor_decision = 'accept', signal_category = 'business' WHERE id = %s", (signal_id,))
    assert steps() == [("sent", "done"), ("otbor", "done"), ("signal", "done"), ("issue", "waiting")]
    labels = [step["label"] for step in _mine(client)["materials"][0]["path"]]
    assert labels[1] == "«Отбор» взял: бизнес-лента" and labels[2] == f"Сигнал №{signal_id}"
    _sql("UPDATE signals SET otbor_decision = 'reject', reject_reason = NULL WHERE id = %s", (signal_id,))
    assert steps() == [("sent", "done"), ("otbor", "stopped")]


def test_cabinet_material_does_not_go_to_bot_notices(people):
    client, _ = people["member"]
    _submit(client, _form(), key="note-0001")
    signal_id = _sql("SELECT signal_id FROM colleague_materials")[0][0]
    _sql("UPDATE signals SET otbor_decision = 'accept', signal_category = 'business' WHERE id = %s", (signal_id,))
    notices = TestClient(api.app).get("/api/external-worker/materials/notices", headers=WORKER)
    assert notices.status_code == 200 and notices.json()["notices"] == []

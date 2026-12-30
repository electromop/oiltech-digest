"""Файл материала и документа по одноразовой ссылке: обычная ссылка в мини-приложении Telegram входа не несёт.

Шов: API ядра на изолированной базе, те же люди и та же форма, что у раздела «Материалы»."""

import pytest
from fastapi.testclient import TestClient

from oiltech_digest import api
from oiltech_digest.db import documents_repo
from tests.test_admission import _sql
from tests.test_cabinet_materials import _form, _submit, people  # noqa: F401: фикстура


def _file_material(client):
    file = ("Отчёт о ГРП.pdf", b"%PDF-1.4 report", "application/pdf")
    return _submit(client, _form(kind="file", url=None), file=file).json()["material"]["id"]


def _document(owner, path, name="Отчёт.docx"):
    return documents_repo.create_document(owner_user_id=owner["id"], filename=name, storage_path=str(path), kind="docx",
                                          size_bytes=10, content_sha256="a" * 64, attestation_text="да")


def _one_time(client, kind, ref):
    return client.post("/api/downloads", json={"kind": kind, "ref": str(ref)})


def test_material_file_is_for_its_author_and_administrators(people):
    material = _file_material(people["member"][0])
    for reader in ("member", "admin"):
        client, _ = people[reader]
        assert client.get(f"/api/materials/{material}/file").content == b"%PDF-1.4 report"
        link = _one_time(client, "material_file", material)
        assert link.status_code == 200 and link.json()["file_name"] == "Отчёт о ГРП.pdf"
        response = TestClient(api.app).get(link.json()["url"])
        assert (response.status_code, response.content) == (200, b"%PDF-1.4 report")
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-disposition"].startswith("attachment;")
        assert TestClient(api.app).get(link.json()["url"]).status_code == 410
    other, _ = people["other"]
    assert other.get(f"/api/materials/{material}/file").status_code == 404
    assert _one_time(other, "material_file", material).status_code == 404


def test_link_of_an_administrator_who_lost_the_role_no_longer_gives_a_colleagues_file(people):
    chief, user = people["admin"]
    link = _one_time(chief, "material_file", _file_material(people["member"][0])).json()
    _sql("UPDATE users SET role = 'user' WHERE id = %s", (user["id"],))
    assert TestClient(api.app).get(link["url"]).status_code == 404


def test_document_file_by_a_one_time_link_is_only_for_its_owner(people, tmp_path):
    path = tmp_path / "report.docx"
    path.write_bytes(b"PK\x03\x04 report")
    (chief, owner), (other, _) = people["admin"], people["other"]
    document = _document(owner, path)
    assert _one_time(other, "document_file", document).status_code == 404
    link = _one_time(chief, "document_file", document).json()
    assert link["file_name"] == "Отчёт.docx"
    assert TestClient(api.app).get(link["url"]).content == b"PK\x03\x04 report"


@pytest.mark.parametrize("ref", ["0", "999", "-1", "1e3", "../../etc/passwd", "9" * 30, ""])
def test_unknown_file_gives_no_link(people, ref):
    for kind in ("material_file", "document_file"):
        assert _one_time(people["admin"][0], kind, ref).status_code == 404


def test_a_file_outside_the_upload_folder_is_never_given(people, tmp_path_factory):
    chief, owner = people["admin"]
    outside = tmp_path_factory.mktemp("other") / "secret.pdf"
    outside.write_bytes(b"%PDF-secret")
    material, document = _file_material(chief), _document(owner, outside)
    _sql("UPDATE colleague_materials SET file_path = %s WHERE id = %s", (str(outside), material))
    for kind, ref, direct in (("material_file", material, f"/api/materials/{material}/file"),
                              ("document_file", document, f"/api/documents/{document}/original")):
        assert _one_time(chief, kind, ref).status_code == 404
        assert chief.get(direct).status_code == 404


def test_a_file_deleted_after_the_link_was_made_is_a_404(people):
    chief, _ = people["admin"]
    material = _file_material(chief)
    link = _one_time(chief, "material_file", material).json()
    assert chief.delete(f"/api/materials/{material}").status_code == 200
    assert TestClient(api.app).get(link["url"]).status_code == 404

"""Файлы загруженных документов на диске ядра: каталог и файл документа для его владельца."""

from __future__ import annotations

from pathlib import Path

from oiltech_digest import config
from oiltech_digest.db import documents_repo


def files_dir() -> Path:
    directory = Path(config.UPLOAD_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def stored_file(document_id: int, owner_user_id: int) -> tuple[Path, str] | None:
    """Путь к файлу и имя для скачивания. Документ чужой, путь вне каталога или файла нет: None."""
    document = documents_repo.get_document(document_id, owner_user_id)
    path = Path(document["storage_path"]).resolve() if document else None
    if path is None or not path.is_relative_to(files_dir().resolve()) or not path.is_file():
        return None
    return path, document["filename"]

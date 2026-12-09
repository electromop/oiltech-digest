"""Свои копии сторонних скриптов фронта: каждый скрипт, который подключает frontend/index.html с /vendor/, лежит в
frontend/public/vendor, и сборка образа копирует frontend/public (иначе в образе его нет, и кабинет в Telegram не
узнает, что он в Telegram). Копия библиотеки Telegram совпадает с отпечатком, записанным в docs/tg_materials_bot.md."""

import hashlib
import re

from oiltech_digest.config import REPO_ROOT

FRONTEND = REPO_ROOT / "frontend"


def test_every_vendor_script_of_the_page_is_in_public():
    page = (FRONTEND / "index.html").read_text(encoding="utf-8")
    scripts = re.findall(r'<script[^>]+src="(/vendor/[^"]+)"', page)
    assert scripts, "index.html без скриптов /vendor/: проверка устарела"
    for src in scripts:
        assert (FRONTEND / "public" / src.lstrip("/")).is_file(), src


def test_image_build_copies_the_public_folder():
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^COPY frontend/public \./public$", dockerfile, flags=re.MULTILINE)
    assert dockerfile.index("COPY frontend/public") < dockerfile.index("vite build")


def test_telegram_library_copy_matches_the_recorded_fingerprint():
    data = (FRONTEND / "public" / "vendor" / "telegram-web-app.js").read_bytes()
    docs = (REPO_ROOT / "docs" / "tg_materials_bot.md").read_text(encoding="utf-8")
    assert hashlib.sha256(data).hexdigest() in docs

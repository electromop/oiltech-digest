"""Страница платформы: вкладку браузера видят все, а не только администратор, и у неё свой значок. Значок лежит в
исходниках фронта, и сборка кладёт его в /assets: корень сборки ядро не раздаёт, файл из frontend/public там бы не нашёлся."""

import re

from oiltech_digest.config import REPO_ROOT

FRONTEND = REPO_ROOT / "frontend"


def test_page_is_named_for_everyone_and_has_its_own_icon():
    page = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert "<title>OilTech Digest</title>" in page
    icon = re.search(r'<link rel="icon" type="image/svg\+xml" href="(/src/[^"]+\.svg)"', page)
    assert icon, "в index.html нет значка из исходников фронта"
    assert (FRONTEND / icon.group(1).lstrip("/")).is_file(), icon.group(1)

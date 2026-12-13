"""SQL до выката ступени 2 кабинета (бот в группе и канал сигналов) совпадает с концом схемы и повторяется без ошибки на
базе, где схема уже стоит."""

from pathlib import Path

from oiltech_digest.db import connection

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "cabinet" / "cabinet-step2-before-deploy.sql"
SCHEMA = ROOT / "oiltech_digest" / "db" / "schema.sql"
START, END = "-- >>> кабинет, ступень 2", "-- <<< кабинет, ступень 2"


def _block(text: str) -> str:
    return text[text.index(START):text.index(END) + len(END)]


def test_before_deploy_block_is_the_schema_block():
    assert _block(SCRIPT.read_text(encoding="utf-8")) == _block(SCHEMA.read_text(encoding="utf-8"))


def test_before_deploy_script_repeats_on_a_ready_schema(isolated_db):
    with connection.get_connection() as conn:
        conn.execute(SCRIPT.read_text(encoding="utf-8"))
        conn.commit()
        tables = {row[0] for row in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()").fetchall()}
        columns = {row[0] for row in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema()"
            " AND table_name = 'users'").fetchall()}
    assert {"bot_outbox", "bot_messages", "channel_posts"} <= tables
    assert "timezone" in columns

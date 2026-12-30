"""SQL до выката раздела «Конференции» совпадает с концом схемы и повторяется без ошибки на базе, где схема уже стоит."""

from pathlib import Path

from oiltech_digest.db import connection

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "industry_events" / "industry-events-before-deploy.sql"
SCHEMA = ROOT / "oiltech_digest" / "db" / "schema.sql"
START, END = "-- >>> отраслевые мероприятия", "-- <<< отраслевые мероприятия"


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
    assert {"industry_events", "industry_event_links", "industry_event_plans"} <= tables

"""Пересчёт сути под суть до 600 знаков (enqueue-summary-recalc): принятые «Отбором» сигналы последних двух недель в
открытых месяцах, без отмеченных «в дайджест»; суть человека и правка людей поверх текста модели остаются. По
умолчанию сухой прогон с числом и ценой; задачи только по --no-dry-run, по полосе пересчётов. Контур целиком: «Отбор»,
обработка ленты, воркер NL с подставной моделью, ядро, витрина."""

from datetime import datetime, timezone

import pytest

from oiltech_digest import cli, signal_summary
from oiltech_digest.db import connection, repository
from oiltech_digest.processing import external_ai
from oiltech_digest.processing.openai_client import AIResponse
from tests.card_pipeline_support import process_feed
from tests.otbor_radar_support import event, page, run_radar, summarize
from tests.otbor_support import answer, article, decide, reject, showcase
from tests.otbor_support import contour, window_of_published  # noqa: F401: фикстуры
from tests.signal_card_support import run_worker
from tests.signal_card_support import user  # noqa: F401: фикстура

FRESH, TAKEN, OLD, MARKED, CLOSED, REJECTED = (
    "Подрядчик начал бурение на шельфе", "Сервисная компания взяла контракт на ремонт скважин",
    "Оператор продлил программу бурения", "Оператор выбрал подрядчика для ГРП",
    "Подрядчик закончил сентябрьскую кампанию", "Котировки нефти выросли за неделю")
FINDING, AUTHORED = "Drilling contractor starts work at the field", "Service company wins a workover contract"
NEW = ("Новая суть: подрядчик начал бурение двадцати скважин. Это меняет загрузку флота. Работы идут по плану. "
       "Подробности о сроках и участниках проекта.")


def _cli(*argv):
    args = cli.build_parser().parse_args(list(argv))
    args.func(args)


def _signal(title):
    with connection.get_connection() as conn:
        return int(conn.execute(
            "SELECT s.id FROM signals s LEFT JOIN articles a ON a.id = s.origin_article_id"
            " WHERE COALESCE(a.title, s.title) = %s", (title,)).fetchone()[0])


def _mark_digest(user, title):
    with connection.get_connection() as conn:
        conn.execute("INSERT INTO article_marks (set_by_user_id, article_id, status) VALUES (%s,"
                     " (SELECT id FROM articles WHERE title = %s), 'digest')", (user["id"], title))
        conn.commit()


def _recalc_jobs():
    with connection.get_connection() as conn:
        return conn.execute(
            "SELECT kind, queue_name, payload_json FROM background_jobs"
            " WHERE payload_json->>'trigger' = 'summary_recalc' ORDER BY id").fetchall()


class NewSummary:
    """Подставная модель «Сути»: новая суть на любую публикацию. Вызовы запоминает."""

    def __init__(self):
        self.calls = []

    def complete_json(self, instructions, user_input, schema, max_output_tokens=900, model=None,
                      reasoning_effort=None):
        self.calls.append(schema["name"])
        assert schema["name"] == "article_summary", "пересчёт зовёт только суть"
        return AIResponse(data={"summary": NEW}, model="gpt-6.1-terra-2026", input_tokens=900, output_tokens=150)


@pytest.fixture()
def pipeline_done(user, contour, window_of_published, monkeypatch):
    """Окно ленты на 3 ноября (октябрь и ноябрь открыты): статьи ленты и находки радара прошли «Отбор», обработку
    ленты и «Суть и перевод»."""
    finding_url, authored_url = "https://contractor.example/start", "https://service.example/workover"
    run_radar(monkeypatch, [event(FINDING, finding_url), event(AUTHORED, authored_url)],
              {finding_url: page(FINDING), authored_url: page(AUTHORED)})
    for title in (FRESH, TAKEN, OLD, MARKED, REJECTED):
        article(title, f"{title}: текст публикации о бурении скважин.")
    article(CLOSED, f"{CLOSED}: текст публикации.", published=datetime(2026, 9, 20, 9, tzinfo=timezone.utc))
    decide(monkeypatch, {**{title: answer() for title in (FRESH, TAKEN, OLD, MARKED, CLOSED, FINDING, AUTHORED)},
                         REJECTED: reject("corporate_promo")})
    process_feed()
    summarize(monkeypatch, {FINDING: ("Подрядчик начал работы", "Короткая суть находки."),
                            AUTHORED: ("Сервисная компания взяла контракт", "Короткая суть находки.")})
    with connection.get_connection() as conn:
        # Принята три недели назад: пересчёты только по двум последним неделям.
        conn.execute("UPDATE signals SET accepted_at = now() - interval '20 days' WHERE id = %s", (_signal(OLD),))
        # Суть, которую поставил человек (как описание автора материала): пересчёт её не трогает.
        conn.execute("UPDATE signals SET card_set_by = card_set_by || '{\"summary\": \"human\"}'::jsonb"
                     " WHERE id = %s", (_signal(AUTHORED),))
        # Прошлые вызовы «Сути» на модели NL: по ним цена (подставная «Суть и перевод» выше дала два вызова).
        for _ in range(3):
            conn.execute("INSERT INTO ai_processing_runs (stage, provider, model, input_tokens, output_tokens,"
                         " total_tokens, cost_usd, status) VALUES ('summary', 'openai', 'gpt-6.1-terra', 1000, 200,"
                         " 1200, 0, 'ok')")
        conn.commit()
    _mark_digest(user, MARKED)
    monkeypatch.setattr("oiltech_digest.config.AI_BULK_LANE_ENABLED", True)


def test_dry_run_counts_accepted_signals_of_two_weeks_in_open_months_and_enqueues_nothing(pipeline_done, capsys):
    capsys.readouterr()

    _cli("enqueue-summary-recalc")

    out = capsys.readouterr().out
    # Лента: свежая и взятая (старая, отмеченная «в дайджест», закрытого сентября и отклонённая мимо); находка: одна
    # (суть человека мимо).
    assert "N=3 (сигналы ленты: 2, находки и материалы: 1)" in out, out
    # (1 000·1 + 200·5) / 10⁶ = 0,002 за вызов; N = 3 → 0,006; выход длиннее в 600/330 раза: 0,00876.
    assert "модель gpt-6.1-terra" in out and "$0.00200 за вызов" in out
    assert "цена ≈ $0.01 по прошлым вызовам, до $0.01" in out
    assert "запускать после пересборки NL" in out
    assert "[dry-run]" in out and _recalc_jobs() == []


def test_jobs_rewrite_the_summary_and_keep_people_edits_and_cards_marked_meanwhile(
        pipeline_done, user, monkeypatch, capsys):
    fresh, taken, finding, authored = _signal(FRESH), _signal(TAKEN), _signal(FINDING), _signal(AUTHORED)
    repository.record_signal_feedback_event(None, "comment_added", signal_id=fresh, user_id=user["id"], applied=True,
                                            corrected_thesis="Правка эксперта поверх сути.")
    before = {one: card["summary"] for one, card in _cards(user).items()}

    _cli("enqueue-summary-recalc", "--no-dry-run")

    jobs = _recalc_jobs()
    assert [(kind, queue) for kind, queue, _ in jobs] == [("process_articles", "external-ai-bulk"),
                                                         ("signal_summary", "external-ai-bulk")]
    assert jobs[0][2]["only"] == ["summary"] and jobs[1][2]["mode"] == "rewrite"
    assert jobs[1][2]["signal_ids"] == [finding]
    # Пока задача ждёт воркера, карточку взятой статьи отметили «в дайджест»: выпуск не меняется под руками.
    _mark_digest(user, TAKEN)
    model = NewSummary()
    monkeypatch.setattr(external_ai, "make_client", lambda offline=False: model)
    monkeypatch.setattr(signal_summary, "make_client", lambda offline=False: model)

    run_worker("external-ai-bulk")

    after = _cards(user)
    # Сигнал ленты получил новую суть статьи мостом, но на карточке правка эксперта поверх.
    assert after[fresh]["summary"] == "Правка эксперта поверх сути."
    with connection.get_connection() as conn:
        assert conn.execute("SELECT summary FROM signals WHERE id = %s", (fresh,)).fetchone()[0] == NEW
    assert after[finding]["summary"] == NEW
    assert after[taken]["summary"] == before[taken]
    assert after[authored]["summary"] == before[authored] == "Короткая суть находки."
    # Отмеченную, пока задача ждала, модели не отдали: за её суть не платим (лента: одна статья, находка: одна).
    assert model.calls == ["article_summary"] * 2
    # Выполненный пересчёт выборку не меняет: повторный запуск оплатил бы те же карточки снова (прогон один, по «да»);
    # отмеченная «в дайджест» выпала.
    capsys.readouterr()
    _cli("enqueue-summary-recalc")
    assert "N=2 (сигналы ленты: 1, находки и материалы: 1)" in capsys.readouterr().out


def _cards(user):
    return {card["id"]: card for name in ("business", "technology")
            for card in showcase(user, name).values()}

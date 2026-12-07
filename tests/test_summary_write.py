"""Запись итога «Сути» держит длину кодом: суть статьи ленты и сигнала не длиннее 600 знаков, обрезка по целым
предложениям, без повторного вызова модели. Контур целиком: «Отбор», воркер NL с подставной моделью, ядро, витрина.
"""

from oiltech_digest import cli
from oiltech_digest.processing import external_ai
from oiltech_digest.processing.openai_client import AIResponse
from tests.otbor_radar_support import event, page, run_radar, summarize
from tests.otbor_support import PUBLISHED, answer, article, decide, showcase
from tests.otbor_support import contour, window_of_published  # noqa: F401: фикстуры
from tests.signal_card_support import run_worker
from tests.signal_card_support import user  # noqa: F401: фикстура

SENTENCE = "Буровой подрядчик начал работы на месторождении."
LONG = " ".join([SENTENCE] * 15)
# Целых предложений, которые входят в 600 знаков: по 48 знаков и пробел между ними.
CUT = " ".join([SENTENCE] * 12)


class FeedModel:
    """Подставная модель обработки ленты: суть: длинная, заголовок: как есть. Вызовы запоминает."""

    def __init__(self):
        self.calls = []

    def complete_json(self, instructions, user_input, schema, max_output_tokens=900, model=None,
                      reasoning_effort=None):
        self.calls.append(schema["name"])
        data = {"summary": LONG} if schema["name"] == "article_summary" else {"title_ru": "Подрядчик начал бурение"}
        return AIResponse(data=data, model="gpt-6.1-terra-2026", input_tokens=900, output_tokens=150)


def test_feed_summary_longer_than_600_is_cut_by_whole_sentences_and_reaches_the_feed_signal(
        user, contour, window_of_published, monkeypatch):
    assert len(LONG) > 600 >= len(CUT) and len(CUT) + 1 + len(SENTENCE) > 600
    title = "Буровой подрядчик начал работы на месторождении"
    article(title, "Текст публикации о бурении.", published=PUBLISHED)
    decide(monkeypatch, {title: answer()})
    model = FeedModel()
    monkeypatch.setattr(external_ai, "make_client", lambda offline=False: model)

    cli.main(["enqueue-process", "--limit", "10"])
    run_worker("external-ai")

    assert showcase(user, "business")[title]["summary"] == CUT
    assert model.calls.count("article_summary") == 1


def test_signal_summary_longer_than_600_is_cut_by_whole_sentences(user, contour, monkeypatch):
    title = "Drilling contractor starts work at the field"
    url = "https://contractor.example/news/start"
    run_radar(monkeypatch, [event(title, url)], {url: page(title)})
    decide(monkeypatch, {title: answer()})

    model = summarize(monkeypatch, {title: ("Подрядчик начал бурение", LONG)})

    assert showcase(user, "business")[title]["summary"] == CUT
    assert [call["schema"] for call in model.calls].count("article_summary") == 1

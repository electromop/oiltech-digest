"""Сверка перепечаток: пару, которую судья уже рассудил в законченной сверке, правило не выдаёт снова; пометку ядро
ставит только по паре, выданной задаче."""

from psycopg.types.json import Json

from oiltech_digest.db import repository
from oiltech_digest.processing import external_ai, reprints
from tests.test_admission import _sql
from tests.test_signal_unified_store import _article, _process, user  # noqa: F401: фикстура


def _judged(a_id, b_id, *, status="ok", dry_run=False, error=None):
    verdict = {"a_id": a_id, "b_id": b_id, "same_event": False, **({"error": error} if error else {})}
    _sql("INSERT INTO background_jobs (kind, status, payload_json, result_json) VALUES ('reprint_review', %s, %s, %s)",
         (status, Json({"pairs": [{"a_id": a_id, "b_id": b_id}], "dry_run": dry_run, "full_check": True}),
          Json({"reprint_review": True, "verdicts": [verdict],
                "stats": {"checked": 1, "reprints": 0, "errors": int(bool(error))}})))


def _pairs():
    return {(row["a_id"], row["b_id"]) for row in reprints.find_candidates(days=14)}


def test_pair_already_judged_is_not_sent_to_the_judge_again(user):
    first = _article(101, title="Halliburton acquires Keystone to expand well construction software",
                     source="World Oil")
    second = _article(102, title="Halliburton acquires Keystone for well construction software", source="Upstream")
    for article in (first, second):
        _process(article, title_ru="Halliburton купила Keystone для программ строительства скважин")
    assert _pairs() == {(first, second)}

    # Не рассужена: упавшая сверка, сухой прогон и ошибка судьи не в счёт.
    _judged(first, second, status="failed")
    _judged(first, second, dry_run=True)
    _judged(first, second, error="timeout")
    assert _pairs() == {(first, second)}

    _judged(second, first)  # номера пары в обратном порядке: та же пара
    assert _pairs() == set()


def test_reprint_mark_only_for_a_pair_issued_to_the_job(user):
    main = _article(111, title="Baker Hughes sells subsea business to Expro for 3.5 billion", source="Upstream")
    copy = _article(112, title="Baker Hughes agrees to sell subsea business to Expro", source="World Oil")
    stranger = _article(113, title="Shell sells stake in North West Shelf to XRG", source="Reuters")
    for article in (main, copy, stranger):
        _process(article)
    job = repository.create_background_job("reprint_review", {"pairs": [{"a_id": main, "b_id": copy}],
                                                              "dry_run": False, "full_check": True},
                                           queue_name="external-ai")

    applied = external_ai.apply_reprint_review_result({"verdicts": [
        {"a_id": copy, "b_id": main, "same_event": True, "primary_id": main, "a_len": 50, "b_len": 100},
        {"a_id": stranger, "b_id": main, "same_event": True, "primary_id": main, "a_len": 50, "b_len": 100},
    ]}, job_id=job["id"])

    assert (applied["applied"], applied["skipped"]) == (1, 1)
    assert _sql("SELECT article_id, primary_id FROM article_reprints ORDER BY article_id") == [(copy, main)]

"""Экран «Скоринг»: повтор имени критерия. Второй «Новый критерий» ложился поверх сохранённого, стирал его слова и вес, и
сумма весов переставала быть 100; удалённый критерий при повторном добавлении терял описание и слова."""

from __future__ import annotations

import pytest

from oiltech_digest.db import repository

PROFILE = "business"


def _criterion(name: str, weight: int, **fields) -> dict:
    return {"name": name, "weight": weight, "description": "", "keywords_json": [], "keywords_en_json": [], **fields}


def _stored() -> dict[str, tuple]:
    return {row["name"]: (float(row["weight"]), row["description"], row["keywords_json"])
            for row in repository.list_enabled_scoring_criteria(PROFILE)}


def test_second_criterion_with_the_same_name_is_refused_and_nothing_changes(isolated_db):
    repository.save_scoring_criteria([_criterion("Эффект", 90), _criterion("Новый критерий", 10, keywords_json=["ГРП"])], PROFILE)
    before = _stored()
    screen = [dict(row) for row in repository.list_enabled_scoring_criteria(PROFILE)]

    with pytest.raises(ValueError, match="есть в списке дважды"):
        repository.save_scoring_criteria([*screen, _criterion(" новый  критерий", 0)], PROFILE)

    assert _stored() == before


def test_deleted_criterion_added_again_comes_back_with_its_words(isolated_db):
    repository.save_scoring_criteria([_criterion("Эффект", 100), _criterion("Зрелость", 0, description="Стадия внедрения",
                                                                            keywords_json=["пилот"])], PROFILE)
    screen = [dict(row) for row in repository.list_enabled_scoring_criteria(PROFILE)]
    repository.delete_scoring_criterion(next(row["id"] for row in screen if row["name"] == "Зрелость"))
    screen = [{**dict(row), "weight": 80} for row in repository.list_enabled_scoring_criteria(PROFILE)]

    repository.save_scoring_criteria([*screen, _criterion("Зрелость", 20)], PROFILE)

    assert _stored() == {"Эффект": (80.0, "", []), "Зрелость": (20.0, "Стадия внедрения", ["пилот"])}

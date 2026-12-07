"""Совпадение ключей тем с текстом (signal_discovery._contains_negative_keyword): по нему ядро подбирает «Карточке»
темы-кандидаты при выдаче её задач и проверки набора правил, а радар считает тему находки.

Правило совпадения прежнее: ключ из букв, цифр и пробелов ищется целым словом, ключ с иероглифами или знаками ищется
подстрокой, регистр, «ё» и лишние пробелы не важны. Шаблон ключа собирается один раз на процесс: у тем сотни ключей, а
встроенный кэш шаблонов re держит 512, и без своего кэша выдача проверки «Карточки» на сотню сигналов шла дольше 30 с,
которые воркер ждёт пакет.
"""

import re

import pytest

from oiltech_digest import signal_discovery, signal_themes


@pytest.mark.parametrize("text, keyword, found", [
    ("Компания начала бурение скважин на шельфе", "бурение", True),
    ("Компания начала перебурение скважин", "бурение", False),
    ("The AI model ranked the candidates", "AI", True),
    ("He said the pilot was a success", "AI", False),
    ("Закачка CO2 в пласт", "co2", True),
    ("Ёмкость резервуаров выросла", "емкость", True),
    ("Работы по  гидроразрыву  пласта", "Гидроразрыву   пласта", True),
    ("Флот ГРП-флот вышел на объект", "ГРП-флот", True),
    ("Новая ГРП-флотилия", "ГРП-флот", True),
    ("Проект 页岩气 запущен", "页岩气", True),
    ("Любой текст", "   ", False),
])
def test_keyword_match_rule_is_unchanged(text, keyword, found):
    assert signal_discovery._contains_negative_keyword(signal_discovery._norm_match_text(text), keyword) is found


def test_each_keyword_pattern_is_built_once_however_many_texts(monkeypatch):
    """Ключей больше, чем у тем на проде (около 960) и чем держит встроенный кэш шаблонов re (512): шаблон каждого
    собирается один раз, а не на каждом тексте, и совпадения те же. Считаются настоящие сборки шаблонов тестовых
    ключей: их делает re._compiler.compile и при re.compile, и при re.search со строкой шаблона."""
    signal_discovery._keyword_matcher.cache_clear()
    built = []
    compile_pattern = re._compiler.compile

    def counting(pattern, *args, **kwargs):
        if isinstance(pattern, str) and "проверочныйключ" in pattern:
            built.append(pattern)
        return compile_pattern(pattern, *args, **kwargs)

    monkeypatch.setattr(re._compiler, "compile", counting)
    keywords = [f"проверочныйключ{number}" for number in range(2000)]
    texts = [signal_discovery._norm_match_text(text) for text in (
        "В тексте проверочныйключ7 и проверочныйключ1999", "Текст без ключей", "Ещё проверочныйключ42")]
    found = [[keyword for keyword in keywords if signal_discovery._contains_negative_keyword(text, keyword)]
             for text in texts]
    assert found == [["проверочныйключ7", "проверочныйключ1999"], [], ["проверочныйключ42"]]
    assert len(built) == len(keywords)


def test_theme_candidates_count_keywords_of_the_theme_and_its_subtags():
    tags = [
        {"id": 1, "parent_id": None, "name": "Бурение", "keywords_json": ["бурение", "долото"],
         "keywords_en_json": ["drilling"]},
        {"id": 2, "parent_id": 1, "name": "Наклонное бурение", "keywords_json": ["роторная управляемая система"],
         "keywords_en_json": ["rss"]},
        {"id": 3, "parent_id": None, "name": "Добыча", "keywords_json": ["добыча", "насос"],
         "keywords_en_json": ["esp"]},
        {"id": 4, "parent_id": None, "name": "Цифровизация", "keywords_json": ["цифровой двойник"],
         "keywords_en_json": ["ai"]},
    ]
    # «ai» внутри Bahrain целым словом не считается: «Цифровизации» в кандидатах нет.
    text = "Роторная управляемая система и новое долото ускорили бурение в Bahrain; ESP на соседнем кусте"
    assert signal_themes.candidates(text, tags) == ["Бурение", "Добыча"]

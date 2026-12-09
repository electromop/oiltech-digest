"""Проверка подписи данных запуска мини-приложения: верная пускает, поддельная, чужого бота, просроченная, пустая и
испорченная нет."""

import time

import pytest

from oiltech_digest import telegram_init_data as tid
from tests.telegram_support import BOT_ID, OTHER_KEY, PUBLIC_HEX, TG_USER, init_data


def _verify(raw: str, **overrides):
    options = {"bot_id": BOT_ID, "public_key_hex": PUBLIC_HEX, "max_age": 3600, **overrides}
    return tid.verify(raw, **options)


def test_valid_signature_gives_the_telegram_user_and_start_param():
    launch = _verify(init_data(start_param="s123", username="ivan_test"))
    assert launch.tg_user_id == TG_USER
    assert launch.username == "ivan_test"
    assert launch.first_name == "Иван"
    assert launch.start_param == "s123"


def test_signature_of_another_key_is_refused():
    with pytest.raises(tid.Refused):
        _verify(init_data(key=OTHER_KEY))


def test_data_changed_after_signing_is_refused():
    raw = init_data(after_signing={"user": '{"id":1,"first_name":"Чужой"}'})
    with pytest.raises(tid.Refused):
        _verify(raw)


def test_signature_for_another_bot_is_refused():
    with pytest.raises(tid.Refused):
        _verify(init_data(bot_id=BOT_ID + 1))


def test_signature_older_than_max_age_is_refused():
    with pytest.raises(tid.Refused, match="устарел"):
        _verify(init_data(auth_date=time.time() - 3601))


def test_signature_from_the_future_is_refused():
    with pytest.raises(tid.Refused):
        _verify(init_data(auth_date=time.time() + 600))


@pytest.mark.parametrize("raw", ["", "   ", "auth_date=1", "user=%7B%7D&signature=abc", "%%%"])
def test_empty_and_broken_data_are_refused(raw):
    with pytest.raises(tid.Refused):
        _verify(raw)


def test_repeated_field_is_refused():
    raw = init_data() + "&auth_date=1"
    with pytest.raises(tid.Refused):
        _verify(raw)


def test_overlong_data_is_refused_before_parsing():
    with pytest.raises(tid.Refused):
        _verify("a=" + "x" * 10_000)


def test_unconfigured_bot_refuses():
    with pytest.raises(tid.NotConfigured):
        _verify(init_data(), bot_id=0)


def test_start_param_is_only_a_short_safe_word():
    assert _verify(init_data(start_param="s123")).start_param == "s123"
    assert _verify(init_data(start_param="<script>")).start_param is None
    assert _verify(init_data(start_param="x" * 65)).start_param is None

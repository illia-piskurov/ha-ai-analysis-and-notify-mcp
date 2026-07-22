from ha_analyzer.settings import get_setting, set_setting


def test_get_setting_returns_default_when_missing():
    assert get_setting("does_not_exist") is None
    assert get_setting("does_not_exist", "fallback") == "fallback"


def test_set_then_get_roundtrip():
    set_setting("notify_guard_bot_name", "guard_bot")
    assert get_setting("notify_guard_bot_name") == "guard_bot"


def test_set_setting_overwrites_existing_value():
    set_setting("k", "v1")
    set_setting("k", "v2")
    assert get_setting("k") == "v2"

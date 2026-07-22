import pytest

from ha_analyzer import config
from ha_analyzer.analysis import alerting
from ha_analyzer.settings import set_setting


def test_notify_guard_config_falls_back_to_env(monkeypatch):
    monkeypatch.setattr(config, "NOTIFY_GUARD_ENABLED", True)
    monkeypatch.setattr(config, "NOTIFY_GUARD_BOT_NAME", "env_bot")
    monkeypatch.setattr(config, "NOTIFY_GUARD_CHAT_ID", "env_chat")

    enabled, bot_name, chat_id = alerting._notify_guard_config()

    assert enabled is True
    assert bot_name == "env_bot"
    assert chat_id == "env_chat"


def test_notify_guard_config_db_setting_overrides_env(monkeypatch):
    monkeypatch.setattr(config, "NOTIFY_GUARD_ENABLED", False)
    monkeypatch.setattr(config, "NOTIFY_GUARD_BOT_NAME", "env_bot")
    set_setting("notify_guard_enabled", "true")
    set_setting("notify_guard_bot_name", "db_bot")

    enabled, bot_name, _ = alerting._notify_guard_config()

    assert enabled is True
    assert bot_name == "db_bot"


@pytest.mark.asyncio
async def test_send_notify_guard_skips_http_when_disabled(monkeypatch):
    calls = []

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **kw):
            calls.append((a, kw))

    monkeypatch.setattr(alerting.httpx, "AsyncClient", lambda **kw: FakeClient())
    set_setting("notify_guard_enabled", "false")

    await alerting._send_notify_guard("gen1", "test message")

    assert calls == []


@pytest.mark.asyncio
async def test_send_notify_guard_skips_http_when_bot_name_missing(monkeypatch):
    calls = []

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **kw):
            calls.append((a, kw))

    monkeypatch.setattr(alerting.httpx, "AsyncClient", lambda **kw: FakeClient())
    monkeypatch.setattr(config, "NOTIFY_GUARD_BOT_NAME", "")
    set_setting("notify_guard_enabled", "true")

    await alerting._send_notify_guard("gen1", "test message")

    assert calls == []


@pytest.mark.asyncio
async def test_send_notify_guard_posts_when_configured(monkeypatch):
    calls = []

    class FakeResponse:
        def raise_for_status(self):
            pass

    class FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json):
            calls.append((url, json))
            return FakeResponse()

    monkeypatch.setattr(alerting.httpx, "AsyncClient", lambda **kw: FakeClient())
    monkeypatch.setattr(config, "NOTIFY_GUARD_URL", "http://example.local:8000")
    set_setting("notify_guard_enabled", "true")
    set_setting("notify_guard_bot_name", "guard_bot")
    set_setting("notify_guard_chat_id", "42")

    await alerting._send_notify_guard("gen1", "alert text")

    assert len(calls) == 1
    url, payload = calls[0]
    assert url == "http://example.local:8000/api/inbound/messages"
    assert payload["bot_name"] == "guard_bot"
    assert payload["chat_id"] == "42"
    assert payload["text"] == "alert text"
    assert payload["source"] == "ha_analyzer"
    assert "gen1" in payload["idempotency_key"]

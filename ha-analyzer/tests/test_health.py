from datetime import datetime, timedelta

import pytest

from ha_analyzer import config
from ha_analyzer.analysis import health
from ha_analyzer.settings import set_setting


def test_heartbeat_roundtrip_and_missing():
    assert health.get_heartbeat_age_seconds("rule_engine") is None
    health.record_heartbeat("rule_engine")
    age = health.get_heartbeat_age_seconds("rule_engine")
    assert age is not None
    assert age < 5


@pytest.mark.asyncio
async def test_watchdog_alerts_when_heartbeat_stale(monkeypatch):
    monkeypatch.setattr(config, "RULE_CHECK_INTERVAL_SECONDS", 60)
    stale_ts = (datetime.utcnow() - timedelta(seconds=1000)).isoformat()
    set_setting("heartbeat_rule_engine", stale_ts)

    alerts = []

    async def fake_send_alert(device_name, verdict):
        alerts.append((device_name, verdict))

    monkeypatch.setattr(health, "send_alert", fake_send_alert)

    await health._check_one("rule_engine")

    assert len(alerts) == 1
    assert "rule_engine" in alerts[0][1]


@pytest.mark.asyncio
async def test_watchdog_respects_cooldown(monkeypatch):
    monkeypatch.setattr(config, "RULE_CHECK_INTERVAL_SECONDS", 60)
    stale_ts = (datetime.utcnow() - timedelta(seconds=1000)).isoformat()
    set_setting("heartbeat_rule_engine", stale_ts)

    alerts = []

    async def fake_send_alert(device_name, verdict):
        alerts.append((device_name, verdict))

    monkeypatch.setattr(health, "send_alert", fake_send_alert)

    await health._check_one("rule_engine")
    await health._check_one("rule_engine")

    assert len(alerts) == 1


@pytest.mark.asyncio
async def test_watchdog_does_not_alert_when_fresh(monkeypatch):
    monkeypatch.setattr(config, "RULE_CHECK_INTERVAL_SECONDS", 60)
    health.record_heartbeat("rule_engine")

    alerts = []

    async def fake_send_alert(device_name, verdict):
        alerts.append((device_name, verdict))

    monkeypatch.setattr(health, "send_alert", fake_send_alert)

    await health._check_one("rule_engine")

    assert alerts == []

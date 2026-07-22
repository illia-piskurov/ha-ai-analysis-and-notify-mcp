from datetime import datetime, timedelta

import pytest

from ha_analyzer.analysis import rule_engine
from ha_analyzer.analysis.rule_engine import _condition_met, check_device
from ha_analyzer.db import get_session
from ha_analyzer.models import Device, DeviceType, RuleTriggerState, TriggerRule


def _make_device_type(session, key="generator") -> DeviceType:
    dtype = DeviceType(key=key, name=key)
    session.add(dtype)
    session.flush()
    return dtype


def _make_device(session, dtype: DeviceType, key="gen1") -> Device:
    device = Device(key=key, name=key, device_type_id=dtype.id)
    session.add(device)
    session.flush()
    return device


def _make_snapshot(device_type_id: int, roles: dict[str, tuple[str | None, bool]]) -> dict:
    return {
        "device_type_id": device_type_id,
        "roles": [
            {"role_key": k, "value": v, "available": avail}
            for k, (v, avail) in roles.items()
        ],
    }


class _FakeBackend:
    pass


# ---------- _condition_met ----------


def test_condition_met_above():
    rule = TriggerRule(role_key="coolant_temp", condition="above", threshold=100)
    assert _condition_met(rule, "110", None) is True
    assert _condition_met(rule, "90", None) is False


def test_condition_met_below():
    rule = TriggerRule(role_key="fuel_level", condition="below", threshold=10)
    assert _condition_met(rule, "5", None) is True
    assert _condition_met(rule, "50", None) is False


def test_condition_met_stuck_equals():
    rule = TriggerRule(role_key="load_percentage", condition="stuck_equals", stuck_value="0")
    assert _condition_met(rule, "0", None) is True
    assert _condition_met(rule, "5", None) is False


def test_condition_met_guard_must_match():
    rule = TriggerRule(
        role_key="load_percentage", condition="stuck_equals", stuck_value="0",
        guard_role_key="running", guard_value="on",
    )
    assert _condition_met(rule, "0", "on") is True
    assert _condition_met(rule, "0", "off") is False
    assert _condition_met(rule, "0", None) is False


def test_condition_met_ignores_known_fault_values():
    rule = TriggerRule(role_key="coolant_temp", condition="above", threshold=100)
    assert _condition_met(rule, "2147483648", None) is False


# ---------- check_device ----------


@pytest.mark.asyncio
async def test_rule_does_not_fire_before_sustained_minutes(monkeypatch):
    session = get_session()
    dtype = _make_device_type(session)
    device = _make_device(session, dtype)
    rule = TriggerRule(
        device_type_id=dtype.id, role_key="coolant_temp", condition="above", threshold=100,
        sustained_minutes=60, cooldown_minutes=60, message_hint="hot: {value}",
    )
    session.add(rule)
    session.commit()
    device_id, rule_id = device.id, rule.id
    session.close()

    monkeypatch.setattr(
        rule_engine, "get_device_snapshot",
        lambda did: _fake_snapshot(dtype.id, {"coolant_temp": ("110", True)}),
    )
    sent = []
    monkeypatch.setattr(rule_engine, "send_alert", _record_alert(sent))

    outcomes = await check_device(device_id, "gen1", _FakeBackend())

    assert outcomes[0].condition_met is True
    assert outcomes[0].sustained_ok is False
    assert outcomes[0].escalated is False
    assert sent == []


@pytest.mark.asyncio
async def test_rule_fires_after_sustained_minutes_elapsed(monkeypatch):
    session = get_session()
    dtype = _make_device_type(session)
    device = _make_device(session, dtype)
    rule = TriggerRule(
        device_type_id=dtype.id, role_key="coolant_temp", condition="above", threshold=100,
        sustained_minutes=60, cooldown_minutes=60, message_hint="{device_name}: hot {value}",
    )
    session.add(rule)
    session.commit()
    device_id, rule_id = device.id, rule.id

    # Штучно відсуваємо condition_since в минуле, ніби умова вже давно виконується.
    state = RuleTriggerState(
        device_id=device_id, trigger_rule_id=rule_id,
        condition_since=datetime.utcnow() - timedelta(minutes=120),
    )
    session.add(state)
    session.commit()
    session.close()

    monkeypatch.setattr(
        rule_engine, "get_device_snapshot",
        lambda did: _fake_snapshot(dtype.id, {"coolant_temp": ("110", True)}),
    )
    sent = []
    monkeypatch.setattr(rule_engine, "send_alert", _record_alert(sent))

    outcomes = await check_device(device_id, "gen1", _FakeBackend())

    assert outcomes[0].sustained_ok is True
    assert outcomes[0].escalated is True
    assert len(sent) == 1
    assert "gen1" in sent[0][1]
    assert "110" in sent[0][1]


@pytest.mark.asyncio
async def test_cooldown_prevents_immediate_reescalation(monkeypatch):
    session = get_session()
    dtype = _make_device_type(session)
    device = _make_device(session, dtype)
    rule = TriggerRule(
        device_type_id=dtype.id, role_key="fuel_level", condition="below", threshold=10,
        sustained_minutes=0, cooldown_minutes=60, message_hint="low fuel: {value}",
    )
    session.add(rule)
    session.commit()
    device_id, rule_id = device.id, rule.id

    state = RuleTriggerState(
        device_id=device_id, trigger_rule_id=rule_id,
        condition_since=datetime.utcnow(),
        last_escalated_at=datetime.utcnow() - timedelta(minutes=5),
    )
    session.add(state)
    session.commit()
    session.close()

    monkeypatch.setattr(
        rule_engine, "get_device_snapshot",
        lambda did: _fake_snapshot(dtype.id, {"fuel_level": ("5", True)}),
    )
    sent = []
    monkeypatch.setattr(rule_engine, "send_alert", _record_alert(sent))

    outcomes = await check_device(device_id, "gen1", _FakeBackend())

    assert outcomes[0].in_cooldown is True
    assert outcomes[0].escalated is False
    assert sent == []


@pytest.mark.asyncio
async def test_unavailable_value_does_not_reset_sustained_progress(monkeypatch):
    """Регресійний тест на баг: транзиторна недоступність сутності (HA "unavailable")
    не повинна скидати вже накопичений condition_since."""
    session = get_session()
    dtype = _make_device_type(session)
    device = _make_device(session, dtype)
    rule = TriggerRule(
        device_type_id=dtype.id, role_key="coolant_temp", condition="above", threshold=100,
        sustained_minutes=60, cooldown_minutes=60, message_hint="hot: {value}",
    )
    session.add(rule)
    session.commit()
    device_id, rule_id = device.id, rule.id

    accumulated_since = datetime.utcnow() - timedelta(minutes=30)
    state = RuleTriggerState(device_id=device_id, trigger_rule_id=rule_id, condition_since=accumulated_since)
    session.add(state)
    session.commit()
    session.close()

    # Сутність тимчасово недоступна цього тику.
    monkeypatch.setattr(
        rule_engine, "get_device_snapshot",
        lambda did: _fake_snapshot(dtype.id, {"coolant_temp": ("unavailable", False)}),
    )
    sent = []
    monkeypatch.setattr(rule_engine, "send_alert", _record_alert(sent))

    outcomes = await check_device(device_id, "gen1", _FakeBackend())

    assert outcomes[0].condition_met is False
    assert sent == []

    session = get_session()
    state = session.query(RuleTriggerState).filter_by(device_id=device_id, trigger_rule_id=rule_id).one()
    assert state.condition_since is not None
    assert abs((state.condition_since - accumulated_since).total_seconds()) < 1
    session.close()


@pytest.mark.asyncio
async def test_use_llm_analysis_true_calls_model_not_template(monkeypatch):
    session = get_session()
    dtype = _make_device_type(session)
    device = _make_device(session, dtype)
    rule = TriggerRule(
        device_type_id=dtype.id, role_key="coolant_temp", condition="above", threshold=100,
        sustained_minutes=0, cooldown_minutes=60, message_hint="аналізуй тренд",
        use_llm_analysis=True,
    )
    session.add(rule)
    session.commit()
    device_id = device.id
    session.close()

    monkeypatch.setattr(
        rule_engine, "get_device_snapshot",
        lambda did: _fake_snapshot(dtype.id, {"coolant_temp": ("110", True)}),
    )
    sent = []
    monkeypatch.setattr(rule_engine, "send_alert", _record_alert(sent))

    llm_calls = []

    async def fake_analyze_triggered_device(**kwargs):
        llm_calls.append(kwargs)

    monkeypatch.setattr(rule_engine, "analyze_triggered_device", fake_analyze_triggered_device)

    outcomes = await check_device(device_id, "gen1", _FakeBackend())

    assert outcomes[0].escalated is True
    assert len(llm_calls) == 1
    assert sent == []


@pytest.mark.asyncio
async def test_disable_llm_analysis_overrides_per_rule_flag(monkeypatch):
    from ha_analyzer import config

    monkeypatch.setattr(config, "DISABLE_LLM_ANALYSIS", True)
    monkeypatch.setattr(rule_engine, "config", config)

    session = get_session()
    dtype = _make_device_type(session)
    device = _make_device(session, dtype)
    rule = TriggerRule(
        device_type_id=dtype.id, role_key="coolant_temp", condition="above", threshold=100,
        sustained_minutes=0, cooldown_minutes=60, message_hint="{device_name}: coolant {value}",
        use_llm_analysis=True,
    )
    session.add(rule)
    session.commit()
    device_id = device.id
    session.close()

    monkeypatch.setattr(
        rule_engine, "get_device_snapshot",
        lambda did: _fake_snapshot(dtype.id, {"coolant_temp": ("110", True)}),
    )
    sent = []
    monkeypatch.setattr(rule_engine, "send_alert", _record_alert(sent))

    llm_calls = []

    async def fake_analyze_triggered_device(**kwargs):
        llm_calls.append(kwargs)

    monkeypatch.setattr(rule_engine, "analyze_triggered_device", fake_analyze_triggered_device)

    outcomes = await check_device(device_id, "gen1", _FakeBackend())

    assert outcomes[0].escalated is True
    assert llm_calls == []
    assert len(sent) == 1


def _fake_snapshot(device_type_id, roles):
    async def _inner(device_id):
        return _make_snapshot(device_type_id, roles)

    return _inner(None)


def _record_alert(sent_list):
    async def _fake(device_name, verdict, **kwargs):
        sent_list.append((device_name, verdict))

    return _fake

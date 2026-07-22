import pytest

from ha_analyzer import service
from ha_analyzer.analysis import alerting
from ha_analyzer.db import get_session
from ha_analyzer.models import Device, DeviceType, Incident


def _make_device(session, key="gen1") -> Device:
    dtype = DeviceType(key="generator", name="Generator")
    session.add(dtype)
    session.flush()
    device = Device(key=key, name=key, device_type_id=dtype.id)
    session.add(device)
    session.commit()
    return device


@pytest.mark.asyncio
async def test_send_alert_creates_incident_and_prefixes_message(monkeypatch):
    session = get_session()
    device = _make_device(session)
    device_id = device.id
    session.close()

    async def fake_call_service(*a, **kw):
        return None

    monkeypatch.setattr(alerting.ha_client, "call_service", fake_call_service)

    await alerting.send_alert(
        "gen1", "coolant_temp занадто високий", device_id=device_id, trigger_rule_id=None, severity="critical"
    )

    session = get_session()
    incidents = session.query(Incident).filter_by(device_id=device_id).all()
    session.close()

    assert len(incidents) == 1
    assert incidents[0].severity == "critical"
    assert incidents[0].message == "coolant_temp занадто високий"
    assert incidents[0].resolved_at is None


@pytest.mark.asyncio
async def test_send_alert_without_device_id_does_not_create_incident(monkeypatch):
    async def fake_call_service(*a, **kw):
        return None

    monkeypatch.setattr(alerting.ha_client, "call_service", fake_call_service)

    await alerting.send_alert("ha_analyzer_worker", "щось зависло")

    session = get_session()
    count = session.query(Incident).count()
    session.close()

    assert count == 0


def test_list_open_incidents_and_resolve(monkeypatch):
    session = get_session()
    device = _make_device(session)
    device_id = device.id
    incident = Incident(device_id=device_id, severity="warning", message="паливо закінчується")
    session.add(incident)
    session.commit()
    incident_id = incident.id
    session.close()

    open_incidents = service.list_open_incidents()
    assert len(open_incidents) == 1
    assert open_incidents[0]["id"] == incident_id
    assert open_incidents[0]["message"] == "паливо закінчується"

    indexed = []
    monkeypatch.setattr(
        service.rag, "index_resolution",
        lambda iid, dtype_key, problem, resolution: indexed.append((iid, dtype_key, problem, resolution)),
    )

    result = service.resolve_incident(incident_id, "долили паливо, перевірили датчик")
    assert result == {"status": "resolved", "incident_id": incident_id}
    assert len(indexed) == 1
    assert indexed[0][0] == incident_id
    assert indexed[0][2] == "паливо закінчується"
    assert indexed[0][3] == "долили паливо, перевірили датчик"

    assert service.list_open_incidents() == []

    session = get_session()
    updated = session.get(Incident, incident_id)
    assert updated.resolved_at is not None
    assert updated.resolution_text == "долили паливо, перевірили датчик"
    session.close()


def test_resolve_incident_not_found():
    assert service.resolve_incident(999999, "текст") == {"status": "not_found"}

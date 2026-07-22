import httpx
import pytest

from ha_analyzer import config
from ha_analyzer.api.app import app


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setattr(config, "HA_ANALYZER_API_TOKEN", "test-token-123")


@pytest.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_requires_auth(client):
    resp = await client.get("/device-types")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_wrong_token_rejected(client):
    resp = await client.get("/device-types", headers={"Authorization": "Bearer wrong"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_device_type_crud_roundtrip(client):
    headers = {"Authorization": "Bearer test-token-123"}

    resp = await client.post(
        "/device-types", json={"key": "generator", "name": "Генератор"}, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["key"] == "generator"

    resp = await client.get("/device-types", headers=headers)
    assert resp.status_code == 200
    types = resp.json()
    assert len(types) == 1
    assert types[0]["key"] == "generator"

    resp = await client.post(
        "/device-types/generator/roles",
        json={"role_key": "coolant_temp", "label": "Температура", "data_type": "numeric", "unit": "°C"},
        headers=headers,
    )
    assert resp.status_code == 200
    role_id = resp.json()["id"]

    resp = await client.delete(f"/roles/{role_id}", headers=headers)
    assert resp.status_code == 200
    assert resp.json() == {"status": "deleted"}


@pytest.mark.asyncio
async def test_create_device_type_unknown_parent_returns_404(client):
    headers = {"Authorization": "Bearer test-token-123"}
    resp = await client.post(
        "/device-types/does-not-exist/roles",
        json={"role_key": "x", "label": "X", "data_type": "numeric"},
        headers=headers,
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_resolve_nonexistent_incident_returns_404(client):
    headers = {"Authorization": "Bearer test-token-123"}
    resp = await client.post(
        "/incidents/999999/resolve", json={"resolution_text": "текст"}, headers=headers
    )
    assert resp.status_code == 404

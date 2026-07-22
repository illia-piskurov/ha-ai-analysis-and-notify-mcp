from datetime import datetime
from typing import Any

import httpx

from . import config
from .config import HA_TOKEN, HA_URL

_HEADERS = {
    "Authorization": f"Bearer {HA_TOKEN}",
    "Content-Type": "application/json",
}


async def get_states() -> list[dict[str, Any]]:
    async with httpx.AsyncClient(base_url=HA_URL, headers=_HEADERS, timeout=30.0) as client:
        resp = await client.get("/api/states")
        resp.raise_for_status()
        return resp.json()


async def get_history(
    entity_ids: list[str],
    start: datetime,
    end: datetime | None = None,
    minimal_response: bool = True,
) -> list[list[dict[str, Any]]]:
    params: dict[str, Any] = {"filter_entity_id": ",".join(entity_ids)}
    if end is not None:
        params["end_time"] = end.isoformat()
    if minimal_response:
        params["minimal_response"] = ""

    async with httpx.AsyncClient(base_url=HA_URL, headers=_HEADERS, timeout=30.0) as client:
        resp = await client.get(f"/api/history/period/{start.isoformat()}", params=params)
        resp.raise_for_status()
        return resp.json()


async def call_service(
    domain: str,
    service: str,
    entity_id: str | None = None,
    data: dict[str, Any] | None = None,
) -> Any:
    payload = dict(data or {})
    if entity_id is not None:
        payload["entity_id"] = entity_id

    async with httpx.AsyncClient(base_url=HA_URL, headers=_HEADERS, timeout=30.0) as client:
        resp = await client.post(f"/api/services/{domain}/{service}", json=payload)
        resp.raise_for_status()
        return resp.json()


if config.MOCK_HA:
    from . import mock_ha as _mock

    get_states = _mock.get_states
    get_history = _mock.get_history
    call_service = _mock.call_service


async def search_entities(query: str, limit: int = 25) -> list[dict[str, Any]]:
    states = await get_states()
    needle = query.lower().strip()
    results = []
    for s in states:
        entity_id = s["entity_id"]
        friendly_name = s.get("attributes", {}).get("friendly_name", "")
        if not needle or needle in entity_id.lower() or needle in friendly_name.lower():
            results.append(
                {
                    "entity_id": entity_id,
                    "friendly_name": friendly_name,
                    "state": s["state"],
                    "unit_of_measurement": s.get("attributes", {}).get("unit_of_measurement"),
                }
            )
        if len(results) >= limit:
            break
    return results

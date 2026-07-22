from datetime import datetime
from typing import Any

import httpx

from .config import HA_TOKEN, HA_URL

_HEADERS = {
    "Authorization": f"Bearer {HA_TOKEN}",
    "Content-Type": "application/json",
}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=HA_URL, headers=_HEADERS, timeout=30.0)


async def get_states() -> list[dict[str, Any]]:
    async with _client() as client:
        resp = await client.get("/api/states")
        resp.raise_for_status()
        return resp.json()


async def get_state(entity_id: str) -> dict[str, Any]:
    async with _client() as client:
        resp = await client.get(f"/api/states/{entity_id}")
        resp.raise_for_status()
        return resp.json()


async def get_history(
    entity_ids: list[str],
    start: datetime,
    end: datetime | None = None,
    minimal_response: bool = True,
) -> list[list[dict[str, Any]]]:
    params: dict[str, Any] = {
        "filter_entity_id": ",".join(entity_ids),
    }
    if end is not None:
        params["end_time"] = end.isoformat()
    if minimal_response:
        params["minimal_response"] = ""

    start_iso = start.isoformat()
    async with _client() as client:
        resp = await client.get(f"/api/history/period/{start_iso}", params=params)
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

    async with _client() as client:
        resp = await client.post(f"/api/services/{domain}/{service}", json=payload)
        resp.raise_for_status()
        return resp.json()

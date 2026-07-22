"""Файловий мок Home Assistant REST API — той самий інтерфейс, що й ha_client,
але читає/пише в JSON-фікстуру замість реального HA. Вмикається через MOCK_HA=true."""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import config


def _store_path() -> Path:
    return Path(config.MOCK_HA_STATE_PATH)


def _load() -> dict[str, Any]:
    path = _store_path()
    if not path.exists():
        return {"entities": {}, "notifications": []}
    return json.loads(path.read_text(encoding="utf-8"))


def _save(data: dict[str, Any]) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def reset() -> None:
    _save({"entities": {}, "notifications": []})


def set_state(
    entity_id: str,
    state: str,
    unit_of_measurement: str | None = None,
    friendly_name: str | None = None,
) -> None:
    """Встановити поточне значення сутності "зараз" і додати точку в історію."""
    data = _load()
    entry = data.setdefault("entities", {}).setdefault(entity_id, {"history": []})
    now = datetime.now().astimezone().isoformat()
    entry["state"] = state
    entry["last_updated"] = now
    if unit_of_measurement is not None:
        entry["unit_of_measurement"] = unit_of_measurement
    if friendly_name is not None:
        entry["friendly_name"] = friendly_name
    entry["history"].append({"state": state, "last_changed": now})
    _save(data)


def seed_history_point(entity_id: str, state: str, hours_ago: float) -> None:
    """Додати синтетичну точку історії в минулому — для сценаріїв з трендом у часі."""
    data = _load()
    entry = data.setdefault("entities", {}).setdefault(entity_id, {"history": []})
    at = (datetime.now().astimezone() - timedelta(hours=hours_ago)).isoformat()
    entry["history"].append({"state": state, "last_changed": at})
    entry["history"].sort(key=lambda p: p["last_changed"])
    _save(data)


def list_notifications() -> list[dict[str, Any]]:
    return _load().get("notifications", [])


async def get_states() -> list[dict[str, Any]]:
    data = _load()
    return [
        {
            "entity_id": entity_id,
            "state": entry.get("state", "unknown"),
            "last_updated": entry.get("last_updated"),
            "attributes": {
                "friendly_name": entry.get("friendly_name", entity_id),
                "unit_of_measurement": entry.get("unit_of_measurement"),
            },
        }
        for entity_id, entry in data.get("entities", {}).items()
    ]


async def get_history(
    entity_ids: list[str],
    start: datetime,
    end: datetime | None = None,
    minimal_response: bool = True,
) -> list[list[dict[str, Any]]]:
    data = _load()
    start_iso = start.isoformat()
    result = []
    for entity_id in entity_ids:
        entry = data.get("entities", {}).get(entity_id, {"history": []})
        points = [
            {
                "entity_id": entity_id,
                "state": p["state"],
                "last_changed": p["last_changed"],
                "last_updated": p["last_changed"],
            }
            for p in entry.get("history", [])
            if p["last_changed"] >= start_iso
        ]
        result.append(points)
    return result


async def call_service(
    domain: str,
    service: str,
    entity_id: str | None = None,
    data: dict[str, Any] | None = None,
) -> Any:
    store = _load()
    store.setdefault("notifications", []).append(
        {"domain": domain, "service": service, "entity_id": entity_id, "data": data}
    )
    _save(store)
    return {"status": "mocked"}

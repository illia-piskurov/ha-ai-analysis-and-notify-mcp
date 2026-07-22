from datetime import datetime, timedelta
from typing import Any

from mcp.server.fastmcp import FastMCP

from . import ha_client

mcp = FastMCP("ha-data-mcp")


@mcp.tool()
async def list_entities(domain: str | None = None, name_contains: str | None = None) -> list[dict[str, Any]]:
    """List Home Assistant entities (all of them, not just voice-exposed ones), with optional filters.

    Args:
        domain: filter by entity domain, e.g. "sensor", "climate", "switch".
        name_contains: case-insensitive substring match against entity_id and friendly_name.
    """
    states = await ha_client.get_states()
    results = []
    for s in states:
        entity_id = s["entity_id"]
        if domain and not entity_id.startswith(f"{domain}."):
            continue
        friendly_name = s.get("attributes", {}).get("friendly_name", "")
        if name_contains:
            needle = name_contains.lower()
            if needle not in entity_id.lower() and needle not in friendly_name.lower():
                continue
        results.append(
            {
                "entity_id": entity_id,
                "state": s["state"],
                "friendly_name": friendly_name,
                "unit_of_measurement": s.get("attributes", {}).get("unit_of_measurement"),
            }
        )
    return results


@mcp.tool()
async def get_state(entity_id: str) -> dict[str, Any]:
    """Get the current state and attributes of a single Home Assistant entity."""
    return await ha_client.get_state(entity_id)


@mcp.tool()
async def get_history(
    entity_id: str,
    hours_back: float = 24,
) -> list[dict[str, Any]]:
    """Get historical state values for one entity over a time window ending now.

    Args:
        entity_id: the entity to fetch history for.
        hours_back: how many hours of history to fetch, counting back from now.
    """
    end = datetime.now().astimezone()
    start = end - timedelta(hours=hours_back)
    result = await ha_client.get_history([entity_id], start, end)
    return result[0] if result else []


@mcp.tool()
async def get_multi_history(
    entity_ids: list[str],
    hours_back: float = 24,
) -> dict[str, list[dict[str, Any]]]:
    """Get historical state values for multiple entities over the same time window, for correlation analysis.

    Args:
        entity_ids: entities to fetch history for, e.g. compressor temperature + outdoor temperature.
        hours_back: how many hours of history to fetch, counting back from now.
    """
    end = datetime.now().astimezone()
    start = end - timedelta(hours=hours_back)
    result = await ha_client.get_history(entity_ids, start, end)
    return {series[0]["entity_id"]: series for series in result if series}


@mcp.tool()
async def call_service(
    domain: str,
    service: str,
    entity_id: str | None = None,
    data: dict[str, Any] | None = None,
) -> Any:
    """Call a Home Assistant service, e.g. domain="switch", service="turn_on", entity_id="switch.foo"."""
    return await ha_client.call_service(domain, service, entity_id, data)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

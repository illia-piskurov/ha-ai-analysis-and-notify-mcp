from typing import Any

from sqlalchemy.orm import joinedload

from .. import ha_client
from ..db import get_session
from ..models import Device, DeviceRoleBinding

UNAVAILABLE_STATES = {"unavailable", "unknown"}


async def get_device_snapshot(device_id: int) -> dict[str, Any]:
    session = get_session()
    try:
        device = (
            session.query(Device)
            .options(
                joinedload(Device.device_type),
                joinedload(Device.role_bindings).joinedload(DeviceRoleBinding.device_type_role),
            )
            .filter(Device.id == device_id)
            .one()
        )

        states = await ha_client.get_states()
        states_by_id = {s["entity_id"]: s for s in states}

        roles = []
        for binding in device.role_bindings:
            role = binding.device_type_role
            state = states_by_id.get(binding.entity_id)
            raw_value = state["state"] if state else None
            roles.append(
                {
                    "role_key": role.role_key,
                    "label": role.label,
                    "unit": role.unit,
                    "data_type": role.data_type,
                    "config": role.config_json,
                    "entity_id": binding.entity_id,
                    "value": raw_value,
                    "last_updated": state.get("last_updated") if state else None,
                    "available": state is not None and raw_value not in UNAVAILABLE_STATES,
                }
            )

        return {
            "device_id": device.id,
            "device_key": device.key,
            "device_name": device.name,
            "device_type_id": device.device_type_id,
            "device_type_key": device.device_type.key,
            "device_type_name": device.device_type.name,
            "roles": roles,
        }
    finally:
        session.close()

import json
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from .. import ha_client
from ..db import get_session
from ..models import DeviceRoleBinding, DeviceTypeRole
from . import rag
from .alerting import send_alert

GET_DEVICE_HISTORY_TOOL: dict[str, Any] = {
    "name": "get_device_history",
    "description": (
        "Отримати історію значень для конкретного показника (ролі) цього пристрою за останні N годин. "
        "Використовуй, коли для висновку потрібно знати тренд чи стабільність значення в часі."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "role_key": {
                "type": "string",
                "description": "Ключ показника зі списку поточних показників, напр. 'coolant_temp'.",
            },
            "hours_back": {
                "type": "number",
                "description": "Скільки годин історії отримати, за замовчуванням 24.",
                "default": 24,
            },
        },
        "required": ["role_key"],
    },
}


def make_history_tool(device_id: int) -> Callable[..., Awaitable[str]]:
    async def get_device_history(role_key: str, hours_back: float = 24) -> str:
        hours_back = float(hours_back)  # деякі локальні моделі присилають числа як рядки
        session = get_session()
        try:
            binding = (
                session.query(DeviceRoleBinding)
                .join(DeviceTypeRole, DeviceRoleBinding.device_type_role_id == DeviceTypeRole.id)
                .filter(DeviceRoleBinding.device_id == device_id, DeviceTypeRole.role_key == role_key)
                .first()
            )
        finally:
            session.close()

        if not binding:
            return f"Роль '{role_key}' не прив'язана до жодної сутності HA для цього пристрою."

        end = datetime.now().astimezone()
        start = end - timedelta(hours=hours_back)
        result = await ha_client.get_history([binding.entity_id], start, end)
        points = result[0] if result else []
        simplified = [{"state": p["state"], "at": p.get("last_changed")} for p in points]
        return json.dumps(simplified, ensure_ascii=False)

    return get_device_history


NOTIFY_TOOL: dict[str, Any] = {
    "name": "notify_anomaly",
    "description": (
        "Надіслати сповіщення про виявлену аномалію на цьому пристрої. Викликай ЦЕЙ інструмент, ТІЛЬКИ "
        "якщо дані дійсно вказують на реальну проблему обладнання (не на несправність/втрату зв'язку "
        "сенсора). Для нормального стану або якщо аномалія — це насправді відомий баг сенсора, цей "
        "інструмент викликати НЕ треба."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "severity": {"type": "string", "enum": ["warning", "critical"]},
            "message": {
                "type": "string",
                "description": "Короткий опис аномалії українською, що піде в текст сповіщення.",
            },
        },
        "required": ["severity", "message"],
    },
}


def make_notify_tool(
    device_id: int, device_name: str, trigger_rule_id: int | None, calls_log: list[dict[str, Any]]
) -> Callable[..., Awaitable[str]]:
    async def notify_anomaly(severity: str, message: str) -> str:
        calls_log.append({"severity": severity, "message": message})
        await send_alert(
            f"{device_name} [{severity}]", message,
            device_id=device_id, trigger_rule_id=trigger_rule_id, severity=severity,
        )
        return "Сповіщення надіслано."

    return notify_anomaly


SEARCH_INCIDENTS_TOOL: dict[str, Any] = {
    "name": "search_similar_incidents",
    "description": (
        "Знайти семантично схожі минулі інциденти цього ж типу обладнання і те, як їх вирішили "
        "(якщо вирішення вже занотовано через resolve_incident). Використовуй, коли поточна "
        "аномалія може бути вже відомою проблемою — щоб урахувати минулий досвід у поясненні."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Короткий опис поточної проблеми українською для пошуку схожих випадків.",
            },
        },
        "required": ["query"],
    },
}


def make_search_incidents_tool(device_type_key: str) -> Callable[..., Awaitable[str]]:
    async def search_similar_incidents(query: str) -> str:
        results = rag.search_resolutions(query, device_type_key=device_type_key)
        if not results:
            return "Схожих вирішених інцидентів не знайдено."
        lines = [f"- (інцидент #{r['incident_id']}) {r['document']}" for r in results]
        return "\n".join(lines)

    return search_similar_incidents

"""Control API — автентифікований HTTP/JSON інтерфейс до `service.py`.

Це мережевий інтерфейс для конфігурування (типи пристроїв, ролі, знання, trigger rules,
пристрої, прив'язки, notify-guard, інциденти) — тонкий MCP-клієнт (окремий проєкт
`ha-analyzer-mcp/`) ходить сюди по мережі замість того, щоб імпортувати БД напряму. Це
дозволяє запускати MCP-сервер локально на машині користувача, а не там, де лежить БД.

Піднімається разом з worker'ом (`analysis/scheduler.run_worker_forever`), не окремим процесом.
"""

from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy.exc import NoResultFound

from .. import config, service

app = FastAPI(title="ha-analyzer control API")


def _require_token(authorization: Annotated[str | None, Header()] = None) -> None:
    if not config.HA_ANALYZER_API_TOKEN:
        raise HTTPException(500, "HA_ANALYZER_API_TOKEN не задано на сервері — Control API вимкнено.")
    expected = f"Bearer {config.HA_ANALYZER_API_TOKEN}"
    if authorization != expected:
        raise HTTPException(401, "Відсутній або невірний Authorization: Bearer <token>.")


auth_dependency = Depends(_require_token)


def _call(fn, *args, **kwargs) -> Any:
    """Виконує service-функцію, мапить типові помилки в зрозумілі HTTP-статуси."""
    try:
        return fn(*args, **kwargs)
    except NoResultFound:
        raise HTTPException(404, "Не знайдено (перевір ключ/id).")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


# ---------- Device types ----------


class CreateDeviceType(BaseModel):
    key: str
    name: str
    description: str = ""


@app.get("/device-types", dependencies=[auth_dependency])
def list_device_types():
    return _call(service.list_device_types)


@app.post("/device-types", dependencies=[auth_dependency])
def create_device_type(body: CreateDeviceType):
    return _call(service.create_device_type, body.key, body.name, body.description)


class AddRole(BaseModel):
    role_key: str
    label: str
    data_type: str
    unit: str | None = None
    normal_min: float | None = None
    normal_max: float | None = None
    warn_above: float | None = None
    warn_below: float | None = None
    critical_above: float | None = None
    critical_below: float | None = None


@app.post("/device-types/{device_type_key}/roles", dependencies=[auth_dependency])
def add_role(device_type_key: str, body: AddRole):
    return _call(service.add_role, device_type_key, **body.model_dump())


@app.delete("/roles/{role_id}", dependencies=[auth_dependency])
def delete_role(role_id: int):
    return _call(service.delete_role, role_id)


class AddKnowledgeNote(BaseModel):
    kind: str
    text: str


@app.post("/device-types/{device_type_key}/knowledge", dependencies=[auth_dependency])
def add_knowledge_note(device_type_key: str, body: AddKnowledgeNote):
    return _call(service.add_knowledge_note, device_type_key, body.kind, body.text)


@app.delete("/knowledge/{note_id}", dependencies=[auth_dependency])
def delete_knowledge_note(note_id: int):
    return _call(service.delete_knowledge_note, note_id)


# ---------- Trigger rules ----------


class AddTriggerRule(BaseModel):
    role_key: str
    condition: str
    message_hint: str
    threshold: float | None = None
    stuck_value: str | None = None
    guard_role_key: str | None = None
    guard_value: str | None = None
    sustained_minutes: float = 0
    cooldown_minutes: float = 60
    severity: str = "warning"
    use_llm_analysis: bool = False


@app.post("/device-types/{device_type_key}/trigger-rules", dependencies=[auth_dependency])
def add_trigger_rule(device_type_key: str, body: AddTriggerRule):
    return _call(service.add_trigger_rule, device_type_key, **body.model_dump())


@app.get("/device-types/{device_type_key}/trigger-rules", dependencies=[auth_dependency])
def list_trigger_rules(device_type_key: str):
    return _call(service.list_trigger_rules, device_type_key)


@app.delete("/trigger-rules/{rule_id}", dependencies=[auth_dependency])
def delete_trigger_rule(rule_id: int):
    return _call(service.delete_trigger_rule, rule_id)


# ---------- Devices ----------


class CreateDevice(BaseModel):
    key: str
    name: str
    device_type_key: str
    ha_area: str | None = None


@app.get("/devices", dependencies=[auth_dependency])
def list_devices():
    return _call(service.list_devices)


@app.post("/devices", dependencies=[auth_dependency])
def create_device(body: CreateDevice):
    return _call(service.create_device, body.key, body.name, body.device_type_key, body.ha_area)


class BindRole(BaseModel):
    role_key: str
    entity_id: str


@app.post("/devices/{device_key}/bindings", dependencies=[auth_dependency])
def bind_role(device_key: str, body: BindRole):
    return _call(service.bind_role, device_key, body.role_key, body.entity_id)


@app.get("/entities/search", dependencies=[auth_dependency])
async def search_entities(q: str):
    return await service.search_entities(q)


# ---------- Notifications ----------


class ConfigureNotifyGuard(BaseModel):
    bot_name: str | None = None
    chat_id: str | None = None
    enabled: bool | None = None


@app.post("/settings/notify-guard", dependencies=[auth_dependency])
def configure_notify_guard(body: ConfigureNotifyGuard):
    return _call(service.configure_notify_guard, body.bot_name, body.chat_id, body.enabled)


@app.get("/settings/notify-guard", dependencies=[auth_dependency])
def get_notify_guard_config():
    return _call(service.get_notify_guard_config)


# ---------- Incidents & resolutions (RAG) ----------


@app.get("/incidents/open", dependencies=[auth_dependency])
def list_open_incidents(limit: int = 20):
    return _call(service.list_open_incidents, limit)


class ResolveIncident(BaseModel):
    resolution_text: str


@app.post("/incidents/{incident_id}/resolve", dependencies=[auth_dependency])
def resolve_incident(incident_id: int, body: ResolveIncident):
    result = _call(service.resolve_incident, incident_id, body.resolution_text)
    if result.get("status") == "not_found":
        raise HTTPException(404, f"Інцидент #{incident_id} не знайдено.")
    return result


@app.get("/incidents/search", dependencies=[auth_dependency])
def find_similar_resolutions(q: str, limit: int = 5):
    return _call(service.find_similar_resolutions, q, limit)

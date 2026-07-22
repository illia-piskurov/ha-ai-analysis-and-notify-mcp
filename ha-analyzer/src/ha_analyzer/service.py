"""Бізнес-логіка конфігурування (типи пристроїв, ролі, знання, trigger rules, пристрої,
прив'язки, notify-guard, інциденти/RAG). Використовується Control API (`api/app.py`) —
раніше та сама логіка була тілами `@mcp.tool()` в `analyzer_mcp.py`, тепер MCP-інтерфейс
переїхав у окремий проєкт `ha-analyzer-mcp/`, що ходить сюди по HTTP."""

from datetime import datetime
from typing import Any

from sqlalchemy.orm import joinedload

from . import config, ha_client
from .analysis import rag
from .db import get_session
from .models import Device, DeviceRoleBinding, DeviceType, DeviceTypeRole, Incident, KnowledgeNote, TriggerRule
from .settings import get_setting, set_setting

# ---------- Device types ----------


def list_device_types() -> list[dict[str, Any]]:
    """List all device types with their roles and knowledge notes."""
    session = get_session()
    try:
        types = session.query(DeviceType).options(joinedload(DeviceType.roles), joinedload(DeviceType.knowledge_notes)).all()
        return [
            {
                "id": t.id,
                "key": t.key,
                "name": t.name,
                "description": t.description,
                "roles": [
                    {
                        "id": r.id,
                        "role_key": r.role_key,
                        "label": r.label,
                        "unit": r.unit,
                        "data_type": r.data_type,
                        "config": r.config_json,
                    }
                    for r in t.roles
                ],
                "knowledge_notes": [
                    {"id": n.id, "kind": n.kind, "text": n.text} for n in t.knowledge_notes
                ],
            }
            for t in types
        ]
    finally:
        session.close()


def create_device_type(key: str, name: str, description: str = "") -> dict[str, Any]:
    """Create a new device type (a category of equipment, e.g. 'generator', 'compressor').

    Args:
        key: unique machine key, lowercase latin, e.g. "generator".
        name: human-readable name, e.g. "Генератор".
        description: short free-text description of what this equipment is.
    """
    session = get_session()
    try:
        dtype = DeviceType(key=key, name=name, description=description or None)
        session.add(dtype)
        session.commit()
        return {"id": dtype.id, "key": dtype.key, "name": dtype.name}
    finally:
        session.close()


def add_role(
    device_type_key: str,
    role_key: str,
    label: str,
    data_type: str,
    unit: str | None = None,
    normal_min: float | None = None,
    normal_max: float | None = None,
    warn_above: float | None = None,
    warn_below: float | None = None,
    critical_above: float | None = None,
    critical_below: float | None = None,
) -> dict[str, Any]:
    """Add a role (a measured/observed quantity) to a device type, e.g. "coolant_temp" for "generator".

    Args:
        device_type_key: key of the device type this role belongs to.
        role_key: short machine key for the role, e.g. "coolant_temp".
        label: human-readable label, e.g. "Температура охолодження".
        data_type: one of "numeric", "binary", "enum", "text".
        unit: physical unit if numeric, e.g. "°C", "bar", "%".
        normal_min/normal_max: normal operating range for numeric roles.
        warn_above/warn_below/critical_above/critical_below: threshold values for numeric roles.
    """
    session = get_session()
    try:
        dtype = session.query(DeviceType).filter_by(key=device_type_key).one()
        role_config: dict[str, Any] = {}
        if normal_min is not None and normal_max is not None:
            role_config["normal_range"] = [normal_min, normal_max]
        for k, v in [
            ("warn_above", warn_above),
            ("warn_below", warn_below),
            ("critical_above", critical_above),
            ("critical_below", critical_below),
        ]:
            if v is not None:
                role_config[k] = v

        role = DeviceTypeRole(
            device_type_id=dtype.id,
            role_key=role_key,
            label=label,
            unit=unit,
            data_type=data_type,
            config_json=role_config or None,
        )
        session.add(role)
        session.commit()
        return {"id": role.id, "role_key": role.role_key}
    finally:
        session.close()


def add_knowledge_note(device_type_key: str, kind: str, text: str) -> dict[str, Any]:
    """Add a knowledge note (fed to the analysis model as context) to a device type.

    Args:
        device_type_key: key of the device type.
        kind: one of "heuristic" (a rule of thumb for spotting anomalies), "known_fault"
            (a known sensor/data quirk, e.g. an overflow value that isn't real), "general"
            (any other background info).
        text: the note itself, in plain language, as it should be shown to the analysis model.
    """
    session = get_session()
    try:
        dtype = session.query(DeviceType).filter_by(key=device_type_key).one()
        note = KnowledgeNote(device_type_id=dtype.id, kind=kind, text=text)
        session.add(note)
        session.commit()
        return {"id": note.id}
    finally:
        session.close()


def delete_role(role_id: int) -> dict[str, str]:
    """Delete a device type role by id."""
    session = get_session()
    try:
        role = session.get(DeviceTypeRole, role_id)
        if role:
            session.delete(role)
            session.commit()
        return {"status": "deleted"}
    finally:
        session.close()


def delete_knowledge_note(note_id: int) -> dict[str, str]:
    """Delete a knowledge note by id."""
    session = get_session()
    try:
        note = session.get(KnowledgeNote, note_id)
        if note:
            session.delete(note)
            session.commit()
        return {"status": "deleted"}
    finally:
        session.close()


# ---------- Trigger rules ----------


def add_trigger_rule(
    device_type_key: str,
    role_key: str,
    condition: str,
    message_hint: str,
    threshold: float | None = None,
    stuck_value: str | None = None,
    guard_role_key: str | None = None,
    guard_value: str | None = None,
    sustained_minutes: float = 0,
    cooldown_minutes: float = 60,
    severity: str = "warning",
    use_llm_analysis: bool = False,
) -> dict[str, Any]:
    """Додати виконуване правило моніторингу до типу пристрою.

    Правило перевіряється в коді (без моделі) на кожному швидкому тику. Основний шлях
    (use_llm_analysis=False) — при спрацюванні message_hint рендериться як готовий шаблон
    сповіщення (без жодного виклику LLM). Модель викликається (use_llm_analysis=True)
    ТІЛЬКИ якщо ти вважаєш, що це правило потребує нюансованого аналізу в момент
    спрацювання (напр. треба дивитись історію/тренд, а не просто поточне значення, або
    відсіювати неоднозначні відомі несправності сенсора) — став цей прапорець свідомо
    і рідко, а не за замовчуванням.

    Args:
        device_type_key: ключ типу пристрою.
        role_key: яку роль (показник) перевіряти.
        condition: "above" (вище порогу), "below" (нижче порогу) або "stuck_equals"
            (значення дорівнює stuck_value — для випадків типу "навантаження застрягло на 0").
        message_hint: якщо use_llm_analysis=False — це ГОТОВИЙ ШАБЛОН тексту сповіщення
            українською з опційними плейсхолдерами {device_name}/{role_key}/{value}/
            {threshold}/{stuck_value} (напр. "Генератор {device_name}: рівень палива {value}%
            нижче критичного порогу {threshold}%"). Якщо use_llm_analysis=True — це короткий
            опис-підказка, що піде в промпт моделі при спрацюванні.
        threshold: порогове значення для condition="above"/"below".
        stuck_value: значення для condition="stuck_equals" (напр. "0").
        guard_role_key/guard_value: опційна друга умова, яка теж має виконуватись
            (напр. guard_role_key="running", guard_value="on" — щоб перевіряти
            навантаження тільки поки генератор працює).
        sustained_minutes: скільки хвилин умова має триматись безперервно перед спрацюванням
            (0 = спрацьовує одразу на першому виявленні).
        cooldown_minutes: мінімальний час між повторними ескалаціями по цьому правилу.
        severity: "warning" або "critical".
        use_llm_analysis: False (за замовчуванням, основний шлях) — сповіщення шле сам код за
            шаблоном message_hint, без жодного виклику моделі під час моніторингу. True —
            при спрацюванні викликається модель для аналізу й написання тексту.
    """
    session = get_session()
    try:
        dtype = session.query(DeviceType).filter_by(key=device_type_key).one()
        rule = TriggerRule(
            device_type_id=dtype.id,
            role_key=role_key,
            condition=condition,
            threshold=threshold,
            stuck_value=stuck_value,
            guard_role_key=guard_role_key,
            guard_value=guard_value,
            sustained_minutes=sustained_minutes,
            cooldown_minutes=cooldown_minutes,
            severity=severity,
            message_hint=message_hint,
            use_llm_analysis=use_llm_analysis,
        )
        session.add(rule)
        session.commit()
        return {"id": rule.id}
    finally:
        session.close()


def list_trigger_rules(device_type_key: str) -> list[dict[str, Any]]:
    """Список усіх trigger rules для типу пристрою."""
    session = get_session()
    try:
        dtype = session.query(DeviceType).filter_by(key=device_type_key).one()
        rules = session.query(TriggerRule).filter_by(device_type_id=dtype.id).all()
        return [
            {
                "id": r.id,
                "role_key": r.role_key,
                "condition": r.condition,
                "threshold": r.threshold,
                "stuck_value": r.stuck_value,
                "guard_role_key": r.guard_role_key,
                "guard_value": r.guard_value,
                "sustained_minutes": r.sustained_minutes,
                "cooldown_minutes": r.cooldown_minutes,
                "severity": r.severity,
                "message_hint": r.message_hint,
                "use_llm_analysis": r.use_llm_analysis,
            }
            for r in rules
        ]
    finally:
        session.close()


def delete_trigger_rule(rule_id: int) -> dict[str, str]:
    """Видалити trigger rule за id."""
    session = get_session()
    try:
        rule = session.get(TriggerRule, rule_id)
        if rule:
            session.delete(rule)
            session.commit()
        return {"status": "deleted"}
    finally:
        session.close()


# ---------- Devices ----------


def list_devices() -> list[dict[str, Any]]:
    """List all configured devices with their role bindings."""
    session = get_session()
    try:
        devices = session.query(Device).options(
            joinedload(Device.device_type),
            joinedload(Device.role_bindings).joinedload(DeviceRoleBinding.device_type_role),
        ).all()
        return [
            {
                "id": d.id,
                "key": d.key,
                "name": d.name,
                "device_type_key": d.device_type.key,
                "bindings": [
                    {"role_key": b.device_type_role.role_key, "entity_id": b.entity_id}
                    for b in d.role_bindings
                ],
            }
            for d in devices
        ]
    finally:
        session.close()


def create_device(key: str, name: str, device_type_key: str, ha_area: str | None = None) -> dict[str, Any]:
    """Create a specific device instance of a given device type, e.g. "generator_1" of type "generator"."""
    session = get_session()
    try:
        dtype = session.query(DeviceType).filter_by(key=device_type_key).one()
        device = Device(key=key, name=name, device_type_id=dtype.id, ha_area=ha_area)
        session.add(device)
        session.commit()
        return {"id": device.id, "key": device.key}
    finally:
        session.close()


def bind_role(device_key: str, role_key: str, entity_id: str) -> dict[str, str]:
    """Bind a device's role to a specific Home Assistant entity_id.

    Use search_entities first to find the correct entity_id.
    """
    session = get_session()
    try:
        device = session.query(Device).filter_by(key=device_key).one()
        role = (
            session.query(DeviceTypeRole)
            .filter_by(device_type_id=device.device_type_id, role_key=role_key)
            .one()
        )
        existing = (
            session.query(DeviceRoleBinding)
            .filter_by(device_id=device.id, device_type_role_id=role.id)
            .first()
        )
        if existing:
            existing.entity_id = entity_id
        else:
            session.add(DeviceRoleBinding(device_id=device.id, device_type_role_id=role.id, entity_id=entity_id))
        session.commit()
        return {"status": "bound", "entity_id": entity_id}
    finally:
        session.close()


async def search_entities(query: str) -> list[dict[str, Any]]:
    """Search Home Assistant entities by id/name substring, to find entity_id values for bind_role."""
    return await ha_client.search_entities(query)


# ---------- Notifications ----------


def configure_notify_guard(
    bot_name: str | None = None, chat_id: str | None = None, enabled: bool | None = None
) -> dict[str, Any]:
    """Налаштувати додатковий канал сповіщень — Notify Guard (власний Telegram-бот через Node-RED).

    Кожен параметр опційний — задавай лише те, що змінюєш, решта лишиться як є. Викликай,
    коли користувач у розмові просить "додай сповіщення в такий-то бот/чат", "вимкни Notify
    Guard" тощо. URL сервісу лишається інфраструктурним налаштуванням у .env (NOTIFY_GUARD_URL)
    і тут не змінюється.

    Args:
        bot_name: назва бота в Notify Guard (значення поля BOT_NAME у Node-RED subflow).
        chat_id: id чату/каналу, куди слати (порожньо — дефолтний чат бота).
        enabled: True — вмикає дублювання сповіщень у Notify Guard, False — вимикає.
    """
    if bot_name is not None:
        set_setting("notify_guard_bot_name", bot_name)
    if chat_id is not None:
        set_setting("notify_guard_chat_id", chat_id)
    if enabled is not None:
        set_setting("notify_guard_enabled", "true" if enabled else "false")
    return get_notify_guard_config()


def get_notify_guard_config() -> dict[str, Any]:
    """Поточна конфігурація Notify Guard (enabled/bot_name/chat_id; url — лише з .env)."""
    enabled_raw = get_setting("notify_guard_enabled")
    return {
        "enabled": (
            enabled_raw.lower() in ("1", "true", "yes")
            if enabled_raw is not None
            else config.NOTIFY_GUARD_ENABLED
        ),
        "bot_name": get_setting("notify_guard_bot_name", config.NOTIFY_GUARD_BOT_NAME),
        "chat_id": get_setting("notify_guard_chat_id", config.NOTIFY_GUARD_CHAT_ID),
        "url": config.NOTIFY_GUARD_URL or "(не задано в .env)",
    }


# ---------- Incidents & resolutions (RAG) ----------


def list_open_incidents(limit: int = 20) -> list[dict[str, Any]]:
    """Список ще не вирішених інцидентів (сповіщень про аномалії), найновіші перші.

    Використовуй, коли користувач каже щось на кшталт "яка там була проблема з генератором"
    або хоче назвати номер інциденту, який щойно вирішив.
    """
    session = get_session()
    try:
        incidents = (
            session.query(Incident)
            .options(joinedload(Incident.device))
            .filter(Incident.resolved_at.is_(None))
            .order_by(Incident.created_at.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": i.id,
                "device_key": i.device.key,
                "device_name": i.device.name,
                "severity": i.severity,
                "message": i.message,
                "created_at": i.created_at.isoformat(),
            }
            for i in incidents
        ]
    finally:
        session.close()


def resolve_incident(incident_id: int, resolution_text: str) -> dict[str, Any]:
    """Позначити інцидент вирішеним і занотувати, як саме — індексується в RAG-базу для
    майбутнього семантичного пошуку (search_similar_incidents в agentic-циклі аналізу).

    Викликай, коли користувач каже, що конкретна проблема (за номером з тексту сповіщення,
    напр. "[#42]", або знайдена через list_open_incidents) вирішена, і описує, що зробили.
    """
    session = get_session()
    try:
        incident = session.get(Incident, incident_id)
        if incident is None:
            return {"status": "not_found"}
        incident.resolved_at = datetime.utcnow()
        incident.resolution_text = resolution_text
        device_type_key = incident.device.device_type.key
        problem_text = incident.message
        session.commit()
    finally:
        session.close()

    rag.index_resolution(incident_id, device_type_key, problem_text, resolution_text)
    return {"status": "resolved", "incident_id": incident_id}


def find_similar_resolutions(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Семантичний пошук у базі вже вирішених інцидентів (та ж RAG-база, що використовує модель
    у agentic-циклі через search_similar_incidents) — для перевірки вручну в розмові."""
    return rag.search_resolutions(query, n_results=limit)

from typing import Any

from mcp.server.fastmcp import FastMCP

from . import client

mcp = FastMCP("ha-analyzer-config")


# ---------- Device types ----------


@mcp.tool()
async def list_device_types() -> list[dict[str, Any]]:
    """List all device types with their roles and knowledge notes."""
    return await client.get("/device-types")


@mcp.tool()
async def create_device_type(key: str, name: str, description: str = "") -> dict[str, Any]:
    """Create a new device type (a category of equipment, e.g. 'generator', 'compressor').

    Args:
        key: unique machine key, lowercase latin, e.g. "generator".
        name: human-readable name, e.g. "Генератор".
        description: short free-text description of what this equipment is.
    """
    return await client.post("/device-types", {"key": key, "name": name, "description": description})


@mcp.tool()
async def add_role(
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
    return await client.post(
        f"/device-types/{device_type_key}/roles",
        {
            "role_key": role_key,
            "label": label,
            "data_type": data_type,
            "unit": unit,
            "normal_min": normal_min,
            "normal_max": normal_max,
            "warn_above": warn_above,
            "warn_below": warn_below,
            "critical_above": critical_above,
            "critical_below": critical_below,
        },
    )


@mcp.tool()
async def add_knowledge_note(device_type_key: str, kind: str, text: str) -> dict[str, Any]:
    """Add a knowledge note (fed to the analysis model as context) to a device type.

    Args:
        device_type_key: key of the device type.
        kind: one of "heuristic" (a rule of thumb for spotting anomalies), "known_fault"
            (a known sensor/data quirk, e.g. an overflow value that isn't real), "general"
            (any other background info).
        text: the note itself, in plain language, as it should be shown to the analysis model.
    """
    return await client.post(f"/device-types/{device_type_key}/knowledge", {"kind": kind, "text": text})


@mcp.tool()
async def delete_role(role_id: int) -> dict[str, str]:
    """Delete a device type role by id."""
    return await client.delete(f"/roles/{role_id}")


@mcp.tool()
async def delete_knowledge_note(note_id: int) -> dict[str, str]:
    """Delete a knowledge note by id."""
    return await client.delete(f"/knowledge/{note_id}")


# ---------- Trigger rules ----------


@mcp.tool()
async def add_trigger_rule(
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
    return await client.post(
        f"/device-types/{device_type_key}/trigger-rules",
        {
            "role_key": role_key,
            "condition": condition,
            "message_hint": message_hint,
            "threshold": threshold,
            "stuck_value": stuck_value,
            "guard_role_key": guard_role_key,
            "guard_value": guard_value,
            "sustained_minutes": sustained_minutes,
            "cooldown_minutes": cooldown_minutes,
            "severity": severity,
            "use_llm_analysis": use_llm_analysis,
        },
    )


@mcp.tool()
async def list_trigger_rules(device_type_key: str) -> list[dict[str, Any]]:
    """Список усіх trigger rules для типу пристрою."""
    return await client.get(f"/device-types/{device_type_key}/trigger-rules")


@mcp.tool()
async def delete_trigger_rule(rule_id: int) -> dict[str, str]:
    """Видалити trigger rule за id."""
    return await client.delete(f"/trigger-rules/{rule_id}")


# ---------- Devices ----------


@mcp.tool()
async def list_devices() -> list[dict[str, Any]]:
    """List all configured devices with their role bindings."""
    return await client.get("/devices")


@mcp.tool()
async def create_device(key: str, name: str, device_type_key: str, ha_area: str | None = None) -> dict[str, Any]:
    """Create a specific device instance of a given device type, e.g. "generator_1" of type "generator"."""
    return await client.post(
        "/devices", {"key": key, "name": name, "device_type_key": device_type_key, "ha_area": ha_area}
    )


@mcp.tool()
async def bind_role(device_key: str, role_key: str, entity_id: str) -> dict[str, str]:
    """Bind a device's role to a specific Home Assistant entity_id.

    Use search_entities first to find the correct entity_id.
    """
    return await client.post(f"/devices/{device_key}/bindings", {"role_key": role_key, "entity_id": entity_id})


@mcp.tool()
async def search_entities(query: str) -> list[dict[str, Any]]:
    """Search Home Assistant entities by id/name substring, to find entity_id values for bind_role."""
    return await client.get("/entities/search", {"q": query})


# ---------- Notifications ----------


@mcp.tool()
async def configure_notify_guard(
    bot_name: str | None = None, chat_id: str | None = None, enabled: bool | None = None
) -> dict[str, Any]:
    """Налаштувати додатковий канал сповіщень — Notify Guard (власний Telegram-бот через Node-RED).

    Кожен параметр опційний — задавай лише те, що змінюєш, решта лишиться як є. Викликай,
    коли користувач у розмові просить "додай сповіщення в такий-то бот/чат", "вимкни Notify
    Guard" тощо. URL сервісу лишається інфраструктурним налаштуванням у .env сервера
    (NOTIFY_GUARD_URL) і тут не змінюється.

    Args:
        bot_name: назва бота в Notify Guard (значення поля BOT_NAME у Node-RED subflow).
        chat_id: id чату/каналу, куди слати (порожньо — дефолтний чат бота).
        enabled: True — вмикає дублювання сповіщень у Notify Guard, False — вимикає.
    """
    return await client.post(
        "/settings/notify-guard", {"bot_name": bot_name, "chat_id": chat_id, "enabled": enabled}
    )


@mcp.tool()
async def get_notify_guard_config() -> dict[str, Any]:
    """Поточна конфігурація Notify Guard (enabled/bot_name/chat_id; url — лише з .env сервера)."""
    return await client.get("/settings/notify-guard")


# ---------- Incidents & resolutions (RAG) ----------


@mcp.tool()
async def list_open_incidents(limit: int = 20) -> list[dict[str, Any]]:
    """Список ще не вирішених інцидентів (сповіщень про аномалії), найновіші перші.

    Використовуй, коли користувач каже щось на кшталт "яка там була проблема з генератором"
    або хоче назвати номер інциденту, який щойно вирішив.
    """
    return await client.get("/incidents/open", {"limit": limit})


@mcp.tool()
async def resolve_incident(incident_id: int, resolution_text: str) -> dict[str, Any]:
    """Позначити інцидент вирішеним і занотувати, як саме — індексується в RAG-базу для
    майбутнього семантичного пошуку (search_similar_incidents в agentic-циклі аналізу).

    Викликай, коли користувач каже, що конкретна проблема (за номером з тексту сповіщення,
    напр. "[#42]", або знайдена через list_open_incidents) вирішена, і описує, що зробили.
    """
    return await client.post(f"/incidents/{incident_id}/resolve", {"resolution_text": resolution_text})


@mcp.tool()
async def find_similar_resolutions(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Семантичний пошук у базі вже вирішених інцидентів (та ж RAG-база, що використовує модель
    у agentic-циклі через search_similar_incidents) — для перевірки вручну в розмові."""
    return await client.get("/incidents/search", {"q": query, "limit": limit})


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

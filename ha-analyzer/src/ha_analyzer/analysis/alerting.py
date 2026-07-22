import logging
from datetime import datetime

import httpx

from .. import config, ha_client
from ..db import get_session
from ..models import Incident
from ..settings import get_setting

logger = logging.getLogger("ha_analyzer.alerts")


def _notify_guard_config() -> tuple[bool, str, str]:
    """bot_name/chat_id/enabled — беруться з БД (налаштовано через ha-analyzer-config MCP),
    з фолбеком на .env, якщо в БД ще нічого не задано. URL лишається лише в .env (інфра)."""
    enabled_raw = get_setting("notify_guard_enabled")
    enabled = (enabled_raw.lower() in ("1", "true", "yes")) if enabled_raw is not None else config.NOTIFY_GUARD_ENABLED
    bot_name = get_setting("notify_guard_bot_name", config.NOTIFY_GUARD_BOT_NAME) or ""
    chat_id = get_setting("notify_guard_chat_id", config.NOTIFY_GUARD_CHAT_ID) or ""
    return enabled, bot_name, chat_id


async def _send_notify_guard(device_name: str, verdict: str) -> None:
    """Дублює сповіщення у власний Node-RED 'Notify Guard' REST-сервіс (Telegram-бот тощо)."""
    enabled, bot_name, chat_id = _notify_guard_config()
    if not enabled:
        return
    if not config.NOTIFY_GUARD_URL or not bot_name:
        logger.warning("Notify Guard увімкнено, але NOTIFY_GUARD_URL/bot_name не задані")
        return

    # Той самий формат ключа ідемпотентності, що й дефолт у Node-RED subflow
    # (джерело-топік-хвилина) — захист від дребезгу при повторних алертах в межах хвилини.
    time_bucket = datetime.utcnow().isoformat(timespec="minutes")
    payload = {
        "bot_name": bot_name,
        "text": verdict,
        "source": "ha_analyzer",
        "idempotency_key": f"ha_analyzer-{device_name}-{time_bucket}",
    }
    if chat_id:
        payload["chat_id"] = chat_id

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(f"{config.NOTIFY_GUARD_URL}/api/inbound/messages", json=payload)
            resp.raise_for_status()
    except Exception:
        logger.exception("Не вдалося надіслати сповіщення через Notify Guard")


def _create_incident(device_id: int, trigger_rule_id: int | None, severity: str, message: str) -> int:
    session = get_session()
    try:
        incident = Incident(
            device_id=device_id, trigger_rule_id=trigger_rule_id, severity=severity, message=message
        )
        session.add(incident)
        session.commit()
        return incident.id
    finally:
        session.close()


async def send_alert(
    device_name: str,
    verdict: str,
    *,
    device_id: int | None = None,
    trigger_rule_id: int | None = None,
    severity: str = "warning",
) -> None:
    # device_id задано лише для реальних аномалій пристрою (не для внутрішніх алертів
    # воркера, напр. health-watchdog) — саме тоді заводимо Incident і додаємо номер у
    # текст, щоб користувач міг пізніше звернутись "проблема #N вирішена так-то".
    if device_id is not None:
        incident_id = _create_incident(device_id, trigger_rule_id, severity, verdict)
        verdict = f"[#{incident_id}] {verdict}"

    logger.warning("[%s] %s", device_name, verdict)
    try:
        await ha_client.call_service(
            "persistent_notification",
            "create",
            data={"title": f"HA Analyzer: {device_name}", "message": verdict},
        )
    except Exception:
        logger.exception("Не вдалося надіслати persistent_notification у HA")

    await _send_notify_guard(device_name, verdict)

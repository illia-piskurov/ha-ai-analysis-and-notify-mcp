import asyncio
import logging
from datetime import datetime, timedelta

from .. import config
from ..settings import get_setting, set_setting
from .alerting import send_alert

logger = logging.getLogger("ha_analyzer.health")

WATCHDOG_ALERT_COOLDOWN_MINUTES = 30


def record_heartbeat(name: str) -> None:
    set_setting(f"heartbeat_{name}", datetime.utcnow().isoformat())


def get_heartbeat_age_seconds(name: str) -> float | None:
    raw = get_setting(f"heartbeat_{name}")
    if raw is None:
        return None
    return (datetime.utcnow() - datetime.fromisoformat(raw)).total_seconds()


def _stale_threshold_seconds(name: str) -> float:
    if name == "rule_engine":
        return 3 * config.RULE_CHECK_INTERVAL_SECONDS
    if name == "scheduler":
        return 3 * config.ANALYSIS_INTERVAL_MINUTES * 60
    raise ValueError(f"Unknown heartbeat name: {name}")


async def _check_one(name: str) -> None:
    age = get_heartbeat_age_seconds(name)
    if age is None or age <= _stale_threshold_seconds(name):
        return

    cooldown_key = f"last_watchdog_alert_{name}"
    last_alert_raw = get_setting(cooldown_key)
    now = datetime.utcnow()
    if last_alert_raw is not None:
        since_last_alert = now - datetime.fromisoformat(last_alert_raw)
        if since_last_alert < timedelta(minutes=WATCHDOG_ALERT_COOLDOWN_MINUTES):
            return

    logger.error("Heartbeat '%s' застарів на %.0f с — воркер, ймовірно, завис/впав", name, age)
    await send_alert(
        "ha_analyzer_worker",
        f"Компонент '{name}' не подавав ознак життя {age / 60:.1f} хв — перевірте процес воркера.",
    )
    set_setting(cooldown_key, now.isoformat())


async def run_health_watchdog(interval_seconds: float) -> None:
    while True:
        for name in ("rule_engine", "scheduler"):
            try:
                await _check_one(name)
            except Exception:
                logger.exception("Перевірка heartbeat '%s' завершилась помилкою", name)
        await asyncio.sleep(interval_seconds)

import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from .. import config
from ..db import get_session
from ..models import Device
from .backend_factory import get_backend
from .health import record_heartbeat, run_health_watchdog
from .loop import analyze_device
from .rule_engine import run_rule_engine_forever

logger = logging.getLogger("ha_analyzer.scheduler")


async def run_all_devices() -> None:
    if config.DISABLE_LLM_ANALYSIS:
        logger.info("DISABLE_LLM_ANALYSIS=true — пропускаю періодичний agentic-аналіз (rule engine далі працює).")
        record_heartbeat("scheduler")
        return

    session = get_session()
    try:
        devices = {d.id: d.name for d in session.query(Device).all()}
    finally:
        session.close()

    if not devices:
        logger.info("Немає жодного налаштованого пристрою — пропускаю прогін.")
        record_heartbeat("scheduler")
        return

    backend = get_backend()
    for device_id, name in devices.items():
        try:
            result = await analyze_device(device_id, name, backend)
            logger.info("[%s] verdict: %s (notifications: %d)", name, result.verdict, len(result.notifications))
        except Exception:
            logger.exception("Аналіз пристрою device_id=%s (%s) завершився помилкою", device_id, name)

    # Heartbeat пишеться незалежно від per-device помилок (вони вже зловлені вище) —
    # застиглий heartbeat означає, що сам цикл scheduler'а завис/впав.
    record_heartbeat("scheduler")


def start_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()
    scheduler.add_job(run_all_devices, "interval", minutes=config.ANALYSIS_INTERVAL_MINUTES)
    scheduler.start()
    logger.info("Планувальник запущено, інтервал: %s хв", config.ANALYSIS_INTERVAL_MINUTES)
    return scheduler


async def run_control_api() -> None:
    """Control API (`api/app.py`) в тому самому asyncio-процесі, що й воркер — так тонкий
    MCP-клієнт (окремий проєкт ha-analyzer-mcp/) може конфігурувати систему по мережі,
    не маючи прямого доступу до БД на цій машині."""
    import uvicorn

    from ..api.app import app as api_app

    if not config.HA_ANALYZER_API_TOKEN:
        logger.warning(
            "HA_ANALYZER_API_TOKEN не задано — Control API стартує, але всі запити "
            "повертатимуть 500. Задай токен у .env, якщо плануєш конфігурувати систему "
            "через мережевий MCP-клієнт."
        )
    uvicorn_config = uvicorn.Config(
        api_app, host=config.HA_ANALYZER_API_HOST, port=config.HA_ANALYZER_API_PORT, log_level="warning"
    )
    server = uvicorn.Server(uvicorn_config)
    logger.info("Control API запущено на %s:%s", config.HA_ANALYZER_API_HOST, config.HA_ANALYZER_API_PORT)
    await server.serve()


async def run_worker_forever() -> None:
    import asyncio

    logging.basicConfig(level=logging.INFO)
    start_scheduler()
    await run_all_devices()  # перший повільний огляд одразу, не чекаючи інтервалу
    # Швидкий поллер trigger rules (без LLM, поки щось не спрацює), watchdog (перевіряє
    # heartbeat обох циклів) і Control API працюють паралельно в одному процесі.
    await asyncio.gather(
        run_rule_engine_forever(config.RULE_CHECK_INTERVAL_SECONDS),
        run_health_watchdog(config.RULE_CHECK_INTERVAL_SECONDS),
        run_control_api(),
    )

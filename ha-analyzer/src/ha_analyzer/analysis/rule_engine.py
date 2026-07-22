import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import joinedload

from .. import config
from ..db import get_session
from ..models import Device, RuleTriggerState, TriggerRule
from .alerting import send_alert
from .backend_factory import get_backend
from .health import record_heartbeat
from .known_fault import is_sensor_fault_value
from .loop import analyze_triggered_device
from .model_backends.base import ModelBackend
from .snapshot import get_device_snapshot

logger = logging.getLogger("ha_analyzer.rule_engine")


@dataclass
class RuleCheckOutcome:
    rule_id: int
    role_key: str
    condition_met: bool
    sustained_ok: bool
    in_cooldown: bool
    escalated: bool
    current_value: str | None


def _condition_met(rule: TriggerRule, value: str | None, guard_value: str | None) -> bool:
    if value is None:
        return False
    if is_sensor_fault_value(value):
        # Відомий баг сенсора (int32 overflow) — не рахуємо як реальне порогове значення.
        return False

    if rule.guard_role_key is not None:
        if guard_value is None or guard_value != rule.guard_value:
            return False

    if rule.condition == "stuck_equals":
        return value == rule.stuck_value

    try:
        numeric = float(value)
    except ValueError:
        return False

    if rule.condition == "above":
        return rule.threshold is not None and numeric > rule.threshold
    if rule.condition == "below":
        return rule.threshold is not None and numeric < rule.threshold
    return False


def _render_template(rule: TriggerRule, device_name: str, value: str | None) -> str:
    """Заповнює message_hint як готовий шаблон нотифікації — без виклику моделі."""
    return rule.message_hint.format(
        device_name=device_name,
        role_key=rule.role_key,
        value=value,
        threshold=rule.threshold,
        stuck_value=rule.stuck_value,
    )


async def check_device(
    device_id: int, device_name: str, backend: ModelBackend | None = None, *, dry_run: bool = False
) -> list[RuleCheckOutcome]:
    """Проганяє всі TriggerRule типу цього пристрою проти поточного знімку.

    dry_run=True (використовує cli `check-once`) тільки оновлює/читає стан і НЕ
    викликає модель навіть якщо правило спрацювало — для дешевого дебагу без токенів.
    """
    snapshot = await get_device_snapshot(device_id)
    values_by_role = {r["role_key"]: r["value"] for r in snapshot["roles"]}
    available_by_role = {r["role_key"]: r["available"] for r in snapshot["roles"]}

    session = get_session()
    try:
        rules = (
            session.query(TriggerRule)
            .filter_by(device_type_id=snapshot["device_type_id"])
            .options(joinedload(TriggerRule.states))
            .all()
        )

        outcomes: list[RuleCheckOutcome] = []
        now = datetime.utcnow()

        for rule in rules:
            value = values_by_role.get(rule.role_key)

            # Дані тимчасово недоступні (мережевий блип, HA перезавантажується тощо) — НЕ
            # чіпаємо стан правила зовсім, щоб не скинути вже накопичений sustained-прогрес
            # через транзиторну проблему, а не реальну зміну показника.
            role_available = available_by_role.get(rule.role_key, False)
            guard_available = available_by_role.get(rule.guard_role_key, False) if rule.guard_role_key else True
            if not role_available or not guard_available:
                outcomes.append(RuleCheckOutcome(rule.id, rule.role_key, False, False, False, False, value))
                continue

            guard_value = values_by_role.get(rule.guard_role_key) if rule.guard_role_key else None
            met = _condition_met(rule, value, guard_value)

            state = session.query(RuleTriggerState).filter_by(device_id=device_id, trigger_rule_id=rule.id).first()
            if state is None:
                state = RuleTriggerState(device_id=device_id, trigger_rule_id=rule.id)
                session.add(state)

            if not met:
                state.condition_since = None
                state.last_escalated_at = None
                session.commit()
                outcomes.append(
                    RuleCheckOutcome(rule.id, rule.role_key, False, False, False, False, value)
                )
                continue

            if state.condition_since is None:
                state.condition_since = now

            sustained_ok = (now - state.condition_since) >= timedelta(minutes=rule.sustained_minutes)
            in_cooldown = (
                state.last_escalated_at is not None
                and (now - state.last_escalated_at) < timedelta(minutes=rule.cooldown_minutes)
            )

            escalated = False
            if sustained_ok and not in_cooldown and not dry_run:
                state.last_escalated_at = now
                session.commit()
                if rule.use_llm_analysis and config.DISABLE_LLM_ANALYSIS:
                    logger.info(
                        "[%s] правило #%s (%s) має use_llm_analysis=True, але DISABLE_LLM_ANALYSIS=true — "
                        "надсилаю за шаблоном без виклику моделі",
                        device_name,
                        rule.id,
                        rule.role_key,
                    )

                if rule.use_llm_analysis and not config.DISABLE_LLM_ANALYSIS:
                    logger.info(
                        "[%s] правило #%s (%s) спрацювало — викликаю аналіз моделі",
                        device_name,
                        rule.id,
                        rule.role_key,
                    )
                    await analyze_triggered_device(
                        device_id=device_id,
                        device_name=device_name,
                        backend=backend or get_backend(),
                        rule_message_hint=rule.message_hint,
                        role_key=rule.role_key,
                        current_value=value,
                        trigger_rule_id=rule.id,
                    )
                else:
                    logger.info(
                        "[%s] правило #%s (%s) спрацювало — надсилаю за шаблоном (без моделі)",
                        device_name,
                        rule.id,
                        rule.role_key,
                    )
                    await send_alert(
                        f"{device_name} [{rule.severity}]", _render_template(rule, device_name, value),
                        device_id=device_id, trigger_rule_id=rule.id, severity=rule.severity,
                    )
                escalated = True
            else:
                session.commit()

            outcomes.append(
                RuleCheckOutcome(rule.id, rule.role_key, True, sustained_ok, in_cooldown, escalated, value)
            )

        return outcomes
    finally:
        session.close()


async def run_rule_engine_once() -> None:
    session = get_session()
    try:
        devices = {d.id: d.name for d in session.query(Device).all()}
    finally:
        session.close()

    if not devices:
        return

    backend = None if config.DISABLE_LLM_ANALYSIS else get_backend()
    for device_id, name in devices.items():
        try:
            await check_device(device_id, name, backend)
        except Exception:
            logger.exception("Перевірка правил для device_id=%s (%s) завершилась помилкою", device_id, name)


async def run_rule_engine_forever(interval_seconds: float) -> None:
    import asyncio

    while True:
        try:
            await run_rule_engine_once()
        except Exception:
            logger.exception("run_rule_engine_once завершився помилкою")
        # Heartbeat пишеться незалежно від успіху/помилки тику — застиглий heartbeat
        # означає, що сам цикл завис/впав (виняток поза цим try), а не що один тик мав помилку.
        record_heartbeat("rule_engine")
        await asyncio.sleep(interval_seconds)

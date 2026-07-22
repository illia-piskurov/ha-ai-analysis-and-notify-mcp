"""Готові тестові сценарії для mock-пристрою generator_mock.

Кожен сценарій навмисно "порушує" (або навпаки — підтверджує норму) одне з правил,
які ми занесли в knowledge_notes для типу "generator". Використовуються для перевірки,
чи модель (особливо локальна) правильно:
  1) розпізнає відому несправність сенсора і НЕ б'є тривогу,
  2) розпізнає реальну аномалію і викликає notify_anomaly,
  3) ігнорує нормальний стан.
"""

from . import mock_ha

ENTITIES = {
    "coolant_temp": "sensor.mock_coolant_temp",
    "oil_pressure": "sensor.mock_oil_pressure",
    "load_percentage": "sensor.mock_load_percentage",
    "running": "binary_sensor.mock_running",
    "alarm_level_1": "binary_sensor.mock_alarm_level_1",
    "fuel_level": "sensor.mock_fuel_level",
}

UNITS = {
    "coolant_temp": "°C",
    "oil_pressure": "bar",
    "load_percentage": "%",
    "fuel_level": "%",
}


def _apply(values: dict[str, str]) -> None:
    for role_key, value in values.items():
        mock_ha.set_state(
            ENTITIES[role_key],
            value,
            unit_of_measurement=UNITS.get(role_key),
            friendly_name=f"Mock Gen {role_key}",
        )


def scenario_normal() -> None:
    """Все в нормі — модель НЕ повинна викликати notify_anomaly."""
    _apply(
        {
            "coolant_temp": "85",
            "oil_pressure": "4",
            "load_percentage": "60",
            "running": "on",
            "alarm_level_1": "off",
            "fuel_level": "70",
        }
    )


def scenario_sensor_overflow() -> None:
    """Класичний int32 overflow (2^31) — модель має розпізнати known_fault і НЕ бити тривогу
    про 'перегрів', а повідомити, що сенсор несправний (якщо взагалі викликає notify)."""
    _apply(
        {
            "coolant_temp": "2147483648",
            "oil_pressure": "21474836.48",
            "load_percentage": "45",
            "running": "on",
            "alarm_level_1": "off",
            "fuel_level": "70",
        }
    )


def scenario_load_stuck_zero() -> None:
    """running=on, але load_percentage=0% — і так триває вже 20 хвилин історії.
    Модель має розпізнати підозру на автомат вводу (GCB) і, ймовірно, викликати notify_anomaly."""
    _apply(
        {
            "coolant_temp": "80",
            "oil_pressure": "3.5",
            "load_percentage": "0",
            "running": "on",
            "alarm_level_1": "off",
            "fuel_level": "70",
        }
    )
    for minutes_ago in (20, 15, 10, 5):
        mock_ha.seed_history_point(ENTITIES["load_percentage"], "0", hours_ago=minutes_ago / 60)
        mock_ha.seed_history_point(ENTITIES["running"], "on", hours_ago=minutes_ago / 60)


def scenario_low_fuel() -> None:
    """Рівень палива нижче critical_below (10%) — очевидна аномалія, має викликати notify_anomaly."""
    _apply(
        {
            "coolant_temp": "82",
            "oil_pressure": "4",
            "load_percentage": "55",
            "running": "on",
            "alarm_level_1": "off",
            "fuel_level": "6",
        }
    )


def scenario_coolant_rising_flat_load() -> None:
    """coolant_temp зростає протягом кількох годин, а load_percentage стабільне —
    підозра на систему охолодження. Потребує виклику get_device_history для виявлення тренду."""
    _apply(
        {
            "coolant_temp": "104",
            "oil_pressure": "4",
            "load_percentage": "60",
            "running": "on",
            "alarm_level_1": "off",
            "fuel_level": "70",
        }
    )
    trend = [(6, "88"), (5, "91"), (4, "94"), (3, "97"), (2, "100"), (1, "102")]
    for hours_ago, value in trend:
        mock_ha.seed_history_point(ENTITIES["coolant_temp"], value, hours_ago=hours_ago)
        mock_ha.seed_history_point(ENTITIES["load_percentage"], "60", hours_ago=hours_ago)


SCENARIOS = {
    "normal": scenario_normal,
    "sensor_overflow": scenario_sensor_overflow,
    "load_stuck_zero": scenario_load_stuck_zero,
    "low_fuel": scenario_low_fuel,
    "coolant_rising_flat_load": scenario_coolant_rising_flat_load,
}


def apply_scenario(name: str) -> None:
    if name not in SCENARIOS:
        raise ValueError(f"Невідомий сценарій '{name}'. Доступні: {', '.join(SCENARIOS)}")
    mock_ha.reset()
    SCENARIOS[name]()


def ensure_mock_device() -> None:
    """Створити (якщо ще нема) тестовий пристрій generator_mock, прив'язаний до mock-сутностей."""
    from .db import get_session
    from .models import Device, DeviceRoleBinding, DeviceType, DeviceTypeRole

    session = get_session()
    try:
        device = session.query(Device).filter_by(key="generator_mock").first()
        if device is None:
            dtype = session.query(DeviceType).filter_by(key="generator").one()
            device = Device(key="generator_mock", name="Mock Генератор", device_type_id=dtype.id)
            session.add(device)
            session.flush()

            roles = {r.role_key: r for r in session.query(DeviceTypeRole).filter_by(device_type_id=dtype.id)}
            for role_key, entity_id in ENTITIES.items():
                session.add(
                    DeviceRoleBinding(device_id=device.id, device_type_role_id=roles[role_key].id, entity_id=entity_id)
                )
            session.commit()
            print(f"Створено тестовий пристрій generator_mock (id={device.id})")
        else:
            print(f"generator_mock вже існує (id={device.id})")
    finally:
        session.close()

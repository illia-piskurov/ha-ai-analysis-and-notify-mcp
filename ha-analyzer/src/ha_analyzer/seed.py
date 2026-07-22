# ПРИМІТКА: цей файл — демо/мок-дані (типи "generator"/"compressor" з прикладними порогами й
# trigger rules) для локальної розробки й мок-сценаріїв (`cli mock-setup`), НЕ для продакшену.
# На проді використовуй `cli init-db` (тільки схема, без демо-даних) і додавай реальні типи/ролі/
# правила через ha-analyzer-config MCP — див. deploy.md.
from .db import get_session, init_db
from .models import DeviceType, DeviceTypeRole, KnowledgeNote, TriggerRule

GENERATOR_ROLES = [
    dict(role_key="coolant_temp", label="Температура охолодження", unit="°C", data_type="numeric",
         config_json={"normal_range": [70, 95], "warn_above": 100, "critical_above": 110}),
    dict(role_key="oil_pressure", label="Тиск оливи", unit="bar", data_type="numeric",
         config_json={"normal_range": [2, 6]}),
    dict(role_key="load_percentage", label="Навантаження", unit="%", data_type="numeric",
         config_json={"normal_range": [0, 100]}),
    dict(role_key="running", label="Працює", unit=None, data_type="binary", config_json=None),
    dict(role_key="alarm_level_1", label="Аварія рівня 1", unit=None, data_type="binary", config_json=None),
    dict(role_key="fuel_level", label="Рівень палива", unit="%", data_type="numeric",
         config_json={"warn_below": 20, "critical_below": 10}),
]

GENERATOR_KNOWLEDGE = [
    ("known_fault",
     "Значення рівно 2147483648 (2^31) або кратне цьому (напр. 21474836.48, 214748364.8) — ознака "
     "int32 overflow / втрати зв'язку по Modbus, а НЕ реальне фізичне значення. Повідомляти як "
     "'сенсор несправний / втрачено зв'язок', а не як 'критичний перегрів чи тиск'."),
    ("heuristic",
     "Якщо running=on І load_percentage=0% одночасно протягом ВСІХ точок історії за останні 15-20 "
     "хвилин (тобто значення не одноразове, а стійке) — це АНОМАЛІЯ: генератор працює, але не подає "
     "навантаження. Ймовірна причина — автомат вводу (GCB) не замкнувся або неправильне підключення "
     "навантаження. Це достатня підстава викликати notify_anomaly із severity='warning', навіть якщо "
     "інші показники (температура, тиск, паливо) в нормі."),
    ("heuristic",
     "Якщо coolant_temp стабільно зростає, а load_percentage не змінюється пропорційно — підозра на "
     "систему охолодження (радіатор, помпа), а не на навантаження двигуна."),
    ("heuristic",
     "alarm_level_1=on при running=off — перевірити тип аварії окремо; не всі аварії рівня 1 є критичними, "
     "деякі можуть бути неактуальними попередженнями (напр. low fuel), поки генератор просто вимкнений."),
]

# Виконувані відповідники GENERATOR_KNOWLEDGE-евристик — перевіряються в коді
# (rule_engine.py) без виклику моделі; модель викликається лише при спрацюванні.
GENERATOR_TRIGGER_RULES = [
    # Основний шлях (use_llm_analysis=False, за замовчуванням) — message_hint це готовий
    # шаблон нотифікації, рендериться і надсилається кодом, без жодного виклику моделі.
    dict(role_key="fuel_level", condition="below", threshold=10, sustained_minutes=0,
         cooldown_minutes=120, severity="critical",
         message_hint="{device_name}: рівень палива критично низький ({value}%, нижче {threshold}%)."),
    dict(role_key="load_percentage", condition="stuck_equals", stuck_value="0",
         guard_role_key="running", guard_value="on", sustained_minutes=15,
         cooldown_minutes=60, severity="warning",
         message_hint="{device_name}: генератор працює, але навантаження стійко дорівнює 0% "
                       "протягом 15+ хвилин — ймовірно, автомат вводу (GCB) не замкнувся."),
    dict(role_key="coolant_temp", condition="above", threshold=110, sustained_minutes=0,
         cooldown_minutes=60, severity="critical",
         message_hint="{device_name}: температура охолодження {value}°C — вище критичного порогу {threshold}°C."),
    # Опційна ескалація до моделі (use_llm_analysis=True) — це найбільш "розмите" з чотирьох
    # правил (повільне тривале зростання, а не різкий стрибок), тому тут варто дати моделі
    # подивитись історію й самій сформулювати нюансований висновок, а не просто розіслати шаблон.
    dict(role_key="coolant_temp", condition="above", threshold=100, sustained_minutes=60,
         cooldown_minutes=120, severity="warning", use_llm_analysis=True,
         message_hint="Температура охолодження стійко вище порогу попередження (100°C) "
                       "протягом години — підозра на систему охолодження."),
]

COMPRESSOR_ROLES = [
    dict(role_key="discharge_temp", label="Температура нагнітання", unit="°C", data_type="numeric",
         config_json={"normal_range": [30, 90], "warn_above": 100}),
    dict(role_key="ambient_temp", label="Температура навколишнього середовища", unit="°C", data_type="numeric",
         config_json=None),
    dict(role_key="load_percentage", label="Навантаження", unit="%", data_type="numeric", config_json=None),
    dict(role_key="running", label="Працює", unit=None, data_type="binary", config_json=None),
]

COMPRESSOR_KNOWLEDGE = [
    ("heuristic",
     "Якщо discharge_temp зростає, а ambient_temp (погода) залишається стабільною — це проблема "
     "компресора (забруднений фільтр, знос), а не сезонний фактор, і потребує уваги."),
]


def seed() -> None:
    init_db()
    session = get_session()
    try:
        if session.query(DeviceType).filter_by(key="generator").first():
            print("Already seeded, skipping.")
            return

        generator = DeviceType(key="generator", name="Генератор", description="Дизель-генераторна установка")
        session.add(generator)
        session.flush()
        for role in GENERATOR_ROLES:
            session.add(DeviceTypeRole(device_type_id=generator.id, **role))
        for kind, text in GENERATOR_KNOWLEDGE:
            session.add(KnowledgeNote(device_type_id=generator.id, kind=kind, text=text))
        for rule in GENERATOR_TRIGGER_RULES:
            session.add(TriggerRule(device_type_id=generator.id, **rule))

        compressor = DeviceType(key="compressor", name="Компресор", description="Повітряний компресор")
        session.add(compressor)
        session.flush()
        for role in COMPRESSOR_ROLES:
            session.add(DeviceTypeRole(device_type_id=compressor.id, **role))
        for kind, text in COMPRESSOR_KNOWLEDGE:
            session.add(KnowledgeNote(device_type_id=compressor.id, kind=kind, text=text))

        session.commit()
        print("Seeded device types: generator, compressor")
    finally:
        session.close()


if __name__ == "__main__":
    seed()

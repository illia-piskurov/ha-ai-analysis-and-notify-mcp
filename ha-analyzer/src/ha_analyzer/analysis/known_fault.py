"""Розпізнавання відомого багу сенсора (int32 overflow) в коді — той самий патерн,
що описаний текстом у knowledge_notes (kind="known_fault") для моделі, але тут
використовується rule_engine'ом, щоб не тригерити хибні спрацювання правил на
значеннях типу 2147483648 (2^31) чи кратних йому."""

_OVERFLOW_VALUE = 2**31


def is_sensor_fault_value(raw_value: str | None) -> bool:
    if raw_value is None:
        return False
    try:
        value = float(raw_value)
    except (TypeError, ValueError):
        return False
    if value == 0:
        return False
    # 2147483648, або кратні йому при різних масштабуваннях (21474836.48, 214748364.8, ...)
    for scale in (1, 10, 100, 1000):
        scaled = value * scale
        if abs(scaled - _OVERFLOW_VALUE) < 1:
            return True
    return False

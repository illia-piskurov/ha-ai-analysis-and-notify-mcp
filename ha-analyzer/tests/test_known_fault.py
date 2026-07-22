import pytest

from ha_analyzer.analysis.known_fault import is_sensor_fault_value


@pytest.mark.parametrize(
    "value",
    ["2147483648", "2147483648.0", "214748364.8", "21474836.48", "2147483.648"],
)
def test_overflow_values_detected(value):
    assert is_sensor_fault_value(value) is True


@pytest.mark.parametrize("value", ["0", "25", "-40", "100.5", "220"])
def test_normal_values_not_flagged(value):
    assert is_sensor_fault_value(value) is False


@pytest.mark.parametrize("value", [None, "unavailable", "unknown", ""])
def test_missing_or_non_numeric_values_not_flagged(value):
    assert is_sensor_fault_value(value) is False

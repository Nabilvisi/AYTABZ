import pytest

from sap_cloud_shared import (
    UnsupportedConversion,
    convert,
    convert_temperature,
)


@pytest.mark.parametrize(
    ("quantity", "si_value"),
    [
        ("length", 1.0),
        ("area", 1.0),
        ("volume", 1.0),
        ("force", 1000.0),
        ("moment", 1000.0),
        ("stress", 1000.0),
        ("mass", 101.97162129779283),
    ],
)
def test_conversion_round_trip_to_si_and_back(quantity: str, si_value: float) -> None:
    external = convert(si_value, quantity, "SI", "kN_m_C")
    round_trip = convert(external, quantity, "kN_m_C", "SI")

    assert round_trip == pytest.approx(si_value, rel=1e-12)


@pytest.mark.parametrize(
    ("quantity", "from_system", "from_value", "to_system", "expected"),
    [
        ("length", "SI", 1.0, "kN_m_C", 1.0),
        ("length", "SI", 1.0, "kip_ft_F", 3.280839895013123),
        ("length", "SI", 1.0, "kip_in_F", 39.37007874015748),
        ("force", "SI", 4448.2216152605, "kip_ft_F", 1.0),
    ],
)
def test_known_length_and_force_conversion(
    quantity: str,
    from_system: str,
    from_value: float,
    to_system: str,
    expected: float,
) -> None:
    actual = convert(from_value, quantity, from_system, to_system)

    assert actual == pytest.approx(expected)


def test_metric_ton_force_conversion() -> None:
    assert convert(1.0, "force", "Tonf_m_C", "SI") == pytest.approx(9806.65)
    assert convert(9806.65, "force", "SI", "Tonf_m_C") == pytest.approx(1.0)


def test_absolute_and_difference_temperature_conversion() -> None:
    assert convert_temperature(25.0, "temperature", "kN_m_C", "SI") == pytest.approx(298.15)
    assert convert_temperature(77.0, "temperature", "kip_in_F", "kN_m_C") == pytest.approx(25.0)
    assert convert_temperature(18.0, "temperature_difference", "kN_m_C", "kip_ft_F") == pytest.approx(32.4)


def test_temperature_rejects_unknown_system_is_not_possible_at_runtime() -> None:
    with pytest.raises(KeyError):
        convert(1.0, "length", "unknown", "SI")  # type: ignore[arg-type]

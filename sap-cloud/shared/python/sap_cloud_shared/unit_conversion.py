from enum import Enum
from typing import Literal


UnitSystem = Literal["SI", "kN_m_C", "kip_ft_F", "kip_in_F", "Tonf_m_C"]
QuantityKind = Literal[
    "length",
    "force",
    "area",
    "volume",
    "moment",
    "stress",
    "force_per_length",
    "force_per_area",
    "mass",
    "acceleration",
    "time",
    "stiffness",
    "temperature",
    "temperature_difference",
]


class UnsupportedConversion(ValueError):
    pass


_SI_BY_SYSTEM = {
    "length": {
        "SI": 1.0,
        "kN_m_C": 1.0,
        "kip_ft_F": 0.3048,
        "kip_in_F": 0.0254,
        "Tonf_m_C": 1.0,
    },
    "force": {
        "SI": 1.0,
        "kN_m_C": 1000.0,
        "kip_ft_F": 4448.2216152605,
        "kip_in_F": 4448.2216152605,
        "Tonf_m_C": 9806.65,
    },
    "moment": {
        "SI": 1.0,
        "kN_m_C": 1000.0,
        "kip_ft_F": 1355.8179483314004,
        "kip_in_F": 112.98482935100003,
        "Tonf_m_C": 9806.65,
    },
    "stress": {
        "SI": 1.0,
        "kN_m_C": 1000.0,
        "kip_ft_F": 47_880.25898033584,
        "kip_in_F": 6_894_757.293168,
        "Tonf_m_C": 9806.65,
    },
    "force_per_length": {
        "SI": 1.0,
        "kN_m_C": 1000.0,
        "kip_ft_F": 14593.902937206364,
        "kip_in_F": 175126.8352464756,
        "Tonf_m_C": 9806.65,
    },
    "force_per_area": {
        "SI": 1.0,
        "kN_m_C": 1000.0,
        "kip_ft_F": 47_880.25898033584,
        "kip_in_F": 6_894_757.293168,
        "Tonf_m_C": 9806.65,
    },
    "mass": {
        "SI": 1.0,
        "kN_m_C": 101.97162129779283,
        "kip_ft_F": 14.593902937206364,
        "kip_in_F": 175.12683524647564,
        "Tonf_m_C": 1000.0,
    },
    "acceleration": {
        "SI": 1.0,
        "kN_m_C": 1.0,
        "kip_ft_F": 0.3048,
        "kip_in_F": 0.0254,
        "Tonf_m_C": 1.0,
    },
    "time": {
        "SI": 1.0,
        "kN_m_C": 1.0,
        "kip_ft_F": 1.0,
        "kip_in_F": 1.0,
        "Tonf_m_C": 1.0,
    },
    "stiffness": {
        "SI": 1.0,
        "kN_m_C": 1000.0,
        "kip_ft_F": 14593.902937206364,
        "kip_in_F": 175126.8352464756,
        "Tonf_m_C": 9806.65,
    },
}


def _factor(quantity: QuantityKind, system: UnitSystem) -> float:
    if quantity == "area":
        return _SI_BY_SYSTEM["length"][system] ** 2
    if quantity == "volume":
        return _SI_BY_SYSTEM["length"][system] ** 3
    if quantity not in _SI_BY_SYSTEM:
        raise UnsupportedConversion(
            f"Unsupported quantity kind '{quantity}'"
        )
    return _SI_BY_SYSTEM[quantity][system]


def convert(
    value: float,
    quantity: QuantityKind,
    from_system: UnitSystem,
    to_system: UnitSystem,
) -> float:
    if not isinstance(value, (int, float)):
        raise TypeError("value must be an int or float")
    if quantity in ("temperature", "temperature_difference"):
        return convert_temperature(value, quantity, from_system, to_system)
    source_factor = _factor(quantity, from_system)
    target_factor = _factor(quantity, to_system)
    canonical_value = float(value) * source_factor
    return canonical_value / target_factor


def to_si(
    value: float,
    quantity: QuantityKind,
    from_system: UnitSystem,
) -> float:
    return convert(value, quantity, from_system, "SI")


def from_si(
    value: float,
    quantity: QuantityKind,
    to_system: UnitSystem,
) -> float:
    return convert(value, quantity, "SI", to_system)


def convert_temperature(
    value: float,
    kind: Literal["temperature", "temperature_difference"],
    from_system: UnitSystem,
    to_system: UnitSystem,
) -> float:
    if kind == "temperature_difference":
        return float(value) * _temperature_difference_factor(from_system) / _temperature_difference_factor(to_system)

    kelvin = _to_kelvin(float(value), from_system)
    return _from_kelvin(kelvin, to_system)


def _to_kelvin(value: float, system: UnitSystem) -> float:
    if system in ("SI", "kN_m_C", "Tonf_m_C"):
        if system == "SI":
            return value
        return value + 273.15
    if system in ("kip_ft_F", "kip_in_F"):
        return (value - 32.0) * 5.0 / 9.0 + 273.15
    raise UnsupportedConversion(f"Unsupported unit system '{system}'")


def _from_kelvin(value: float, system: UnitSystem) -> float:
    if system == "SI":
        return value
    if system in ("kN_m_C", "Tonf_m_C"):
        return value - 273.15
    if system in ("kip_ft_F", "kip_in_F"):
        return (value - 273.15) * 9.0 / 5.0 + 32.0
    raise UnsupportedConversion(f"Unsupported unit system '{system}'")


def _temperature_difference_factor(system: UnitSystem) -> float:
    if system in ("SI", "kN_m_C", "Tonf_m_C"):
        return 1.0
    if system in ("kip_ft_F", "kip_in_F"):
        return 5.0 / 9.0
    raise UnsupportedConversion(f"Unsupported unit system '{system}'")


class UnitConversionEngine:
    @staticmethod
    def convert(
        value: float,
        quantity: QuantityKind,
        from_system: UnitSystem,
        to_system: UnitSystem,
    ) -> float:
        return convert(value, quantity, from_system, to_system)

    @staticmethod
    def to_si(
        value: float,
        quantity: QuantityKind,
        from_system: UnitSystem,
    ) -> float:
        return to_si(value, quantity, from_system)

    @staticmethod
    def from_si(
        value: float,
        quantity: QuantityKind,
        to_system: UnitSystem,
    ) -> float:
        return from_si(value, quantity, to_system)

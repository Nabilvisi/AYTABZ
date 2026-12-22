import pytest

from app.s2k import parse_s2k, serialize_s2k
from sap_cloud_shared import StructuralModel


def sample_model() -> dict:
    return {
        "name": "Round Trip Frame",
        "units": "SI",
        "materials": [
            {
                "id": "MAT1",
                "name": "Steel",
                "type": "steel",
                "elastic_modulus": 200e9,
                "shear_modulus": 77e9,
                "poisson_ratio": 0.3,
                "density": 7850,
            }
        ],
        "frame_sections": [
            {
                "kind": "rectangular",
                "id": "SEC1",
                "material_id": "MAT1",
                "width": 0.2,
                "height": 0.3,
            }
        ],
        "restraints": [
            {"id": "R-J1", "fixed": [True, True, True, False, False, False]}
        ],
        "joints": [
            {"id": "J1", "position": [0, 0, 0], "restraint_id": "R-J1"},
            {"id": "J2", "position": [3, 0, 0]},
        ],
        "frames": [
            {
                "id": "F1",
                "joint_i_id": "J1",
                "joint_j_id": "J2",
                "section_id": "SEC1",
            }
        ],
        "load_patterns": [
            {"id": "DL", "name": "Dead", "type": "DEAD", "self_weight_multiplier": 1.0}
        ],
        "load_cases": [
            {"id": "LC1", "name": "Dead Load", "type": "linear_static", "load_patterns": {"DL": 1.0}}
        ],
        "frame_loads": [
            {
                "id": "FL1",
                "frame_id": "F1",
                "pattern_id": "DL",
                "type": "distributed",
                "direction": "V3",
                "relative_positions": [0.0, 1.0],
                "values": [-10000.0, -10000.0],
            }
        ],
        "combinations": [
            {"id": "U1", "name": "Ultimate", "type": "strength", "factors": {"LC1": 1.4}}
        ],
    }


@pytest.mark.parametrize("unit_system", ["SI", "kN_m_C", "kip_ft_F", "kip_in_F", "Tonf_m_C"])
def test_s2k_round_trip_unit_systems(unit_system: str) -> None:
    model = StructuralModel.model_validate(sample_model())

    text = serialize_s2k(model, unit_system)
    parsed = parse_s2k(text)

    assert parsed.name == model.name
    assert parsed.units == "SI"
    assert parsed.joints[0].position == pytest.approx(model.joints[0].position)
    assert parsed.joints[1].position == pytest.approx(model.joints[1].position)
    assert parsed.materials[0].elastic_modulus == pytest.approx(
        model.materials[0].elastic_modulus,
        rel=1e-8,
    )
    assert parsed.frames[0].id == "F1"
    assert parsed.frame_loads[0].values[0] == pytest.approx(
        model.frame_loads[0].values[0],
        rel=1e-8,
    )
    assert parsed.combinations[0].factors == {"LC1": 1.4}


def test_s2k_core_table_headers_are_present() -> None:
    text = serialize_s2k(StructuralModel.model_validate(sample_model()))

    for table in (
        "PROGRAM CONTROL",
        "JOINT COORDINATES",
        "MATERIAL PROPERTIES",
        "FRAME SECTION PROPERTIES",
        "CONNECTIVITY - FRAME",
        "CONNECTIVITY - AREA",
        "JOINT RESTRAINT ASSIGNMENTS",
        "LOAD PATTERN DEFINITIONS",
        "FRAME LOADS",
        "COMBINATION DEFINITIONS",
    ):
        assert f'TABLE "{table}"' in text

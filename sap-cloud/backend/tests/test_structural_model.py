import pytest
from pydantic import ValidationError

from sap_cloud_shared import StructuralModel


def valid_model_data() -> dict:
    return {
        "name": "Two-joint frame",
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
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0]},
            {"id": "J2", "position": [3.0, 0.0, 0.0]},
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
            {"id": "DL", "name": "Dead", "type": "DEAD"}
        ],
        "load_cases": [
            {"id": "LC1", "name": "Static", "load_patterns": {"DL": 1.0}}
        ],
        "combinations": [
            {"id": "U1", "name": "Ultimate", "factors": {"LC1": 1.4}}
        ],
    }


def test_structural_model_accepts_valid_canonical_si_model() -> None:
    model = StructuralModel.model_validate(valid_model_data())

    assert model.name == "Two-joint frame"
    assert model.units == "SI"
    assert len(model.frames) == 1


def test_structural_model_rejects_unknown_frame_reference() -> None:
    data = valid_model_data()
    data["frames"][0]["joint_j_id"] = "UNKNOWN"

    with pytest.raises(ValidationError, match="Unknown joint_j_id"):
        StructuralModel.model_validate(data)


def test_structural_model_rejects_extra_fields() -> None:
    data = valid_model_data()
    data["unexpected"] = True

    with pytest.raises(ValidationError):
        StructuralModel.model_validate(data)

import asyncio

from app.solver import AnalysisRequest, DirectStiffnessBackend
from sap_cloud_shared import StructuralModel


def test_six_meter_cantilever_matches_displacement_and_support_moment() -> None:
    length = 6.0
    elastic_modulus = 200e9
    second_moment = 8e-5
    load = 10_000.0
    width = 0.1
    height = (12.0 * second_moment / width) ** (1.0 / 3.0)

    model = StructuralModel.model_validate({
        "name": "First acceptance cantilever",
        "materials": [{
            "id": "STEEL",
            "name": "Structural steel",
            "type": "steel",
            "elastic_modulus": elastic_modulus,
            "shear_modulus": 77e9,
            "poisson_ratio": 0.3,
            "density": 0.0,
        }],
        "frame_sections": [{
            "kind": "rectangular",
            "id": "SECTION",
            "material_id": "STEEL",
            "width": width,
            "height": height,
        }],
        "restraints": [{
            "id": "FIXED",
            "fixed": [True, True, True, True, True, True],
        }],
        "joints": [
            {"id": "FIXED-END", "position": [0.0, 0.0, 0.0], "restraint_id": "FIXED"},
            {"id": "FREE-END", "position": [length, 0.0, 0.0]},
        ],
        "frames": [{
            "id": "CANTILEVER",
            "joint_i_id": "FIXED-END",
            "joint_j_id": "FREE-END",
            "section_id": "SECTION",
        }],
        "load_patterns": [{"id": "LOAD", "name": "Tip load", "type": "OTHER"}],
        "joint_loads": [{
            "id": "TIP-LOAD",
            "joint_id": "FREE-END",
            "pattern_id": "LOAD",
            "values": [0.0, 0.0, -load, 0.0, 0.0, 0.0],
        }],
    })

    async def no_progress(_value: float, _message: str) -> None:
        return None

    result = asyncio.run(
        DirectStiffnessBackend().analyze(AnalysisRequest(model=model), no_progress)
    )
    tip_displacement = abs(result.displacements["FREE-END"][2])
    fixed_end_moment = abs(result.reactions["FIXED-END"][4])
    expected_displacement = load * length**3 / (3.0 * elastic_modulus * second_moment)
    expected_moment = load * length

    assert abs(tip_displacement - expected_displacement) / expected_displacement < 0.005
    assert abs(fixed_end_moment - expected_moment) / expected_moment < 0.005

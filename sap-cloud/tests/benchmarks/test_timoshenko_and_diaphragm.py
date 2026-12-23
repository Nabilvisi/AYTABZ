"""Closed-form verification benchmarks for Timoshenko shear deformation and rigid diaphragm constraints."""

from app.analysis import linear_static_detailed
from sap_cloud_shared import StructuralModel


def test_timoshenko_deep_cantilever_includes_shear_deflection() -> None:
    """Deep rectangular cantilever tip deflection matches PL^3/(3EI) + PL/(G*As) within 0.5%."""
    E = 200e9
    G = 77e9
    b = 0.2
    h = 0.6  # deep beam L/h = 2.0
    L = 1.2
    P = 100_000.0
    I = b * h**3 / 12.0
    As = (5.0 / 6.0) * (b * h)

    base = {
        "name": "Deep cantilever",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": E, "shear_modulus": G, "poisson_ratio": 0.3, "density": 0.0}],
        "frame_sections": [{"kind": "rectangular", "id": "R1", "material_id": "S", "width": b, "height": h}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [L, 0.0, 0.0]},
        ],
        "frames": [{"id": "F1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "R1", "formulation": "timoshenko"}],
        "load_patterns": [{"id": "L", "name": "Tip", "type": "OTHER", "self_weight_multiplier": 0.0}],
        "joint_loads": [{"id": "JL", "joint_id": "J2", "pattern_id": "L", "values": [0.0, 0.0, -P, 0.0, 0.0, 0.0]}],
    }

    res_timo = linear_static_detailed(StructuralModel.model_validate(base))
    d_timo = abs(res_timo.displacements["J2"][2])
    expected_timo = (P * L**3) / (3.0 * E * I) + (P * L) / (G * As)
    assert abs(d_timo - expected_timo) / expected_timo < 0.005

    base["frames"][0]["formulation"] = "euler_bernoulli"
    res_eb = linear_static_detailed(StructuralModel.model_validate(base))
    d_eb = abs(res_eb.displacements["J2"][2])
    assert d_timo > d_eb


def test_rigid_diaphragm_enforces_in_plane_rigid_body_kinematics() -> None:
    """Rigid diaphragm (Z-normal) enforces equal X/Y translation and torsion across floor nodes."""
    model = StructuralModel.model_validate({
        "name": "Diaphragm frame",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": 200e9, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 0.0}],
        "frame_sections": [{"kind": "w_shape", "id": "W12X40", "material_id": "S", "designation": "W12X40"}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "diaphragms": [{"id": "D1", "master_joint_id": "J3", "joint_ids": ["J3", "J4"], "normal_axis": "Z"}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [6.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J3", "position": [0.0, 0.0, 3.5], "diaphragm_id": "D1"},
            {"id": "J4", "position": [6.0, 0.0, 3.5], "diaphragm_id": "D1"},
        ],
        "frames": [
            {"id": "C1", "joint_i_id": "J1", "joint_j_id": "J3", "section_id": "W12X40"},
            {"id": "C2", "joint_i_id": "J2", "joint_j_id": "J4", "section_id": "W12X40"},
        ],
        "load_patterns": [{"id": "W", "name": "Wind", "type": "WIND", "self_weight_multiplier": 0.0}],
        "joint_loads": [{"id": "JL", "joint_id": "J3", "pattern_id": "W", "values": [50_000.0, 0.0, 0.0, 0.0, 0.0, 0.0]}],
    })
    res = linear_static_detailed(model)
    ux_3 = res.displacements["J3"][0]
    ux_4 = res.displacements["J4"][0]
    assert ux_3 > 0.0
    assert abs(ux_3 - ux_4) / ux_3 < 1e-4

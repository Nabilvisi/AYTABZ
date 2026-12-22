import asyncio
import math

from app.analysis import modal_analysis
from app.nonlinear import p_delta
from app.solver import AnalysisRequest, DirectStiffnessBackend
from sap_cloud_shared import StructuralModel


def _run_static(model: StructuralModel):
    async def noop(value: float, message: str) -> None:
        return None

    return asyncio.run(DirectStiffnessBackend().analyze(AnalysisRequest(model=model), noop))


def test_cantilever_tip_deflection() -> None:
    E = 200e9
    b, h = 0.1, 0.2
    I = b * h**3 / 12.0
    L = 3.0
    P = 10_000.0
    model = StructuralModel.model_validate({
        "name": "Cantilever tip point load",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": E, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 7850}],
        "frame_sections": [{"kind": "rectangular", "id": "R1", "material_id": "S", "width": b, "height": h}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [L, 0.0, 0.0]},
        ],
        "frames": [{"id": "F1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "R1"}],
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD"}],
        "frame_loads": [{
            "id": "L1", "frame_id": "F1", "pattern_id": "DL",
            "type": "point", "direction": "V3", "relative_positions": [1.0], "values": [-P],
        }],
    })
    res = _run_static(model)
    numerical = abs(res.displacements["J2"][2])
    analytical = P * L**3 / (3.0 * E * I)
    assert abs(numerical - analytical) / analytical < 0.01


def test_cantilever_udl_tip_deflection() -> None:
    E = 200e9
    b, h = 0.15, 0.3
    I = b * h**3 / 12.0
    L = 4.0
    w = 5_000.0
    model = StructuralModel.model_validate({
        "name": "Cantilever UDL",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": E, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 7850}],
        "frame_sections": [{"kind": "rectangular", "id": "R1", "material_id": "S", "width": b, "height": h}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [L, 0.0, 0.0]},
        ],
        "frames": [{"id": "F1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "R1"}],
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD"}],
        "frame_loads": [{
            "id": "L1", "frame_id": "F1", "pattern_id": "DL",
            "type": "distributed", "direction": "V3", "relative_positions": [0.0, 1.0], "values": [-w],
        }],
    })
    res = _run_static(model)
    numerical = abs(res.displacements["J2"][2])
    analytical = w * L**4 / (8.0 * E * I)
    assert abs(numerical - analytical) / analytical < 0.01


def test_simply_supported_udl_midspan() -> None:
    E = 200e9
    b, h = 0.2, 0.4
    I = b * h**3 / 12.0
    L = 6.0
    w = 20_000.0
    model = StructuralModel.model_validate({
        "name": "Simply supported beam UDL",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": E, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 7850}],
        "frame_sections": [{"kind": "rectangular", "id": "R1", "material_id": "S", "width": b, "height": h}],
        "restraints": [
            {"id": "PIN", "fixed": [True, True, True, True, False, True]},
            {"id": "ROL", "fixed": [False, True, True, True, False, True]},
        ],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "PIN"},
            {"id": "J2", "position": [L / 2.0, 0.0, 0.0]},
            {"id": "J3", "position": [L, 0.0, 0.0], "restraint_id": "ROL"},
        ],
        "frames": [
            {"id": "F1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "R1"},
            {"id": "F2", "joint_i_id": "J2", "joint_j_id": "J3", "section_id": "R1"},
        ],
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD"}],
        "frame_loads": [
            {"id": "L1", "frame_id": "F1", "pattern_id": "DL", "type": "distributed", "direction": "V3", "relative_positions": [0.0, 1.0], "values": [-w]},
            {"id": "L2", "frame_id": "F2", "pattern_id": "DL", "type": "distributed", "direction": "V3", "relative_positions": [0.0, 1.0], "values": [-w]},
        ],
    })
    res = _run_static(model)
    numerical = abs(res.displacements["J2"][2])
    analytical = 5.0 * w * L**4 / (384.0 * E * I)
    assert abs(numerical - analytical) / analytical < 0.01


def test_portal_sway_stiffness() -> None:
    E = 200e9
    b, h = 0.2, 0.2
    I = b * h**3 / 12.0
    H = 3.0
    P = 15_000.0
    # Single fixed-guided column in Z direction with lateral load P in +X
    model = StructuralModel.model_validate({
        "name": "Portal column sway",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": E, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 7850}],
        "frame_sections": [{"kind": "rectangular", "id": "R1", "material_id": "S", "width": b, "height": h}],
        "restraints": [
            {"id": "FIX", "fixed": [True, True, True, True, True, True]},
            {"id": "GUIDED", "fixed": [False, True, True, True, True, True]},
        ],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [0.0, 0.0, H], "restraint_id": "GUIDED"},
        ],
        "frames": [{"id": "F1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "R1"}],
        "load_patterns": [{"id": "WL", "name": "Wind", "type": "WIND"}],
        "frame_loads": [{
            "id": "L1", "frame_id": "F1", "pattern_id": "WL",
            "type": "point", "direction": "V3", "relative_positions": [1.0], "values": [P],
        }],
    })
    res = _run_static(model)
    numerical_k = P / abs(res.displacements["J2"][0])
    analytical_k = 12.0 * E * I / H**3
    assert abs(numerical_k - analytical_k) / analytical_k < 0.01


def test_three_dimensional_truss_extension() -> None:
    E = 200e9
    d = 0.02
    area = math.pi * d**2 / 4.0
    length = 2.0
    force = 10_000.0
    model = StructuralModel.model_validate({
        "name": "3D axial bar",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": E, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 7850}],
        "frame_sections": [{"kind": "circular", "id": "C1", "material_id": "S", "diameter": d}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [length, 0.0, 0.0]},
        ],
        "frames": [{"id": "F1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "C1"}],
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD"}],
        "frame_loads": [{
            "id": "L1", "frame_id": "F1", "pattern_id": "DL",
            "type": "point", "direction": "P", "relative_positions": [1.0], "values": [force],
        }],
    })
    res = _run_static(model)
    numerical = abs(res.displacements["J2"][0])
    analytical = force * length / (area * E)
    assert abs(numerical - analytical) / analytical < 0.01


def test_shell_plate_deflection_is_positive() -> None:
    E = 30e9
    t = 0.2
    model = StructuralModel.model_validate({
        "name": "Clamped shell slab",
        "materials": [{"id": "C", "name": "Concrete", "elastic_modulus": E, "shear_modulus": 12.5e9, "poisson_ratio": 0.2, "density": 2400}],
        "area_sections": [{"id": "SLAB", "material_id": "C", "thickness": t, "type": "shell"}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [4.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J3", "position": [4.0, 4.0, 0.0]},
            {"id": "J4", "position": [0.0, 4.0, 0.0], "restraint_id": "FIX"},
        ],
        "areas": [{"id": "A1", "joint_ids": ["J1", "J2", "J3", "J4"], "section_id": "SLAB"}],
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD"}],
        "area_loads": [{"id": "AL1", "area_id": "A1", "pattern_id": "DL", "type": "uniform", "direction": "FZ", "value": -10_000.0}],
    })
    res = _run_static(model)
    assert res.displacements["J3"][2] < 0.0


def test_cantilever_fundamental_frequency() -> None:
    # SDOF lumped mass M at tip of massless/light cantilever: f = sqrt(3EI / (M*L^3)) / (2*pi)
    E = 200e9
    b, h = 0.1, 0.2
    I = b * h**3 / 12.0
    L = 3.0
    tip_mass = 500.0
    model = StructuralModel.model_validate({
        "name": "SDOF cantilever modal",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": E, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 1e-6}],
        "frame_sections": [{"kind": "rectangular", "id": "R1", "material_id": "S", "width": b, "height": h}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [L, 0.0, 0.0], "mass": [tip_mass, tip_mass, tip_mass]},
        ],
        "frames": [{"id": "F1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "R1"}],
    })
    frequencies, periods, _ = modal_analysis(model)
    k_tip = 3.0 * E * I / L**3
    analytical_f1 = math.sqrt(k_tip / tip_mass) / (2.0 * math.pi)
    assert any(abs(f - analytical_f1) / analytical_f1 < 0.01 for f in frequencies)
    assert periods[0] > 0.0


def test_p_delta_amplifies_lateral_displacement_under_compression() -> None:
    E = 200e9
    b, h = 0.15, 0.15
    H = 4.0
    model = StructuralModel.model_validate({
        "name": "Column P-Delta",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": E, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 7850}],
        "frame_sections": [{"kind": "rectangular", "id": "R1", "material_id": "S", "width": b, "height": h}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [0.0, 0.0, H]},
        ],
        "frames": [{"id": "F1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "R1"}],
        "load_patterns": [{"id": "COMB", "name": "Combined", "type": "DEAD"}],
        "frame_loads": [
            {"id": "AX", "frame_id": "F1", "pattern_id": "COMB", "type": "point", "direction": "P", "relative_positions": [1.0], "values": [-200_000.0]},
            {"id": "LAT", "frame_id": "F1", "pattern_id": "COMB", "type": "point", "direction": "V3", "relative_positions": [1.0], "values": [5_000.0]},
        ],
    })
    res_linear = _run_static(model)
    linear_disp = abs(res_linear.displacements["J2"][0])
    res_pdelta = p_delta(model, load_factor=1.0)
    assert res_pdelta.converged
    assert res_pdelta.roof_displacement > linear_disp

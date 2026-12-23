"""Milestone M7 verification benchmarks: Constant-strain patch test, NAFEMS FV2 beam modal, and independent OpenSeesPy cross-verification."""

import math

import numpy as np
import pytest

from app.analysis import linear_static_detailed, modal_analysis_detailed
from app.dynamics import BilinearSDOFRestoring, hht_alpha_integrate
from app.fea_kernel import assemble_system
from app.opensees_adapter import OpenSeesAdapter, is_opensees_available
from app.postprocess import area_stress_centroids
from sap_cloud_shared import StructuralModel


def test_constant_strain_membrane_patch_test() -> None:
    """Master prompt §18.1: Constant-strain patch test <= 0.01% under uniform uniaxial tension."""
    E = 200e9
    nu = 0.25
    t = 0.1
    Lx, Ly = 2.0, 1.0
    sigma0 = 10.0e6  # 10 MPa uniform tension in X
    # Total force on right edge (y in [0, 1]): F = sigma0 * t * Ly = 1,000,000 N -> 500 kN at each right corner
    fx_node = 0.5 * sigma0 * t * Ly

    model = StructuralModel.model_validate({
        "name": "Constant-strain patch",
        "units": "SI",
        "materials": [{"id": "M1", "name": "Steel", "elastic_modulus": E, "shear_modulus": E / (2 * (1 + nu)), "poisson_ratio": nu, "density": 0.0}],
        "area_sections": [{"id": "MEM", "material_id": "M1", "thickness": t, "type": "membrane"}],
        "restraints": [
            {"id": "PIN_X0Y0", "fixed": [True, True, True, True, True, True]},
            {"id": "ROL_X0Y1", "fixed": [True, False, True, True, True, True]},
            {"id": "Z_ONLY", "fixed": [False, False, True, True, True, True]},
        ],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "PIN_X0Y0"},
            {"id": "J2", "position": [Lx, 0.0, 0.0], "restraint_id": "Z_ONLY"},
            {"id": "J3", "position": [Lx, Ly, 0.0], "restraint_id": "Z_ONLY"},
            {"id": "J4", "position": [0.0, Ly, 0.0], "restraint_id": "ROL_X0Y1"},
        ],
        "areas": [{"id": "A1", "joint_ids": ["J1", "J2", "J3", "J4"], "section_id": "MEM"}],
        "load_patterns": [{"id": "L", "name": "Tension", "type": "OTHER", "self_weight_multiplier": 0.0}],
        "load_cases": [{"id": "LC1", "name": "Tension", "type": "linear_static", "load_patterns": {"L": 1.0}}],
        "joint_loads": [
            {"id": "F2", "joint_id": "J2", "pattern_id": "L", "values": [fx_node, 0.0, 0.0, 0.0, 0.0, 0.0]},
            {"id": "F3", "joint_id": "J3", "pattern_id": "L", "values": [fx_node, 0.0, 0.0, 0.0, 0.0, 0.0]},
        ],
    })
    res = linear_static_detailed(model)
    ux_expected = (sigma0 / E) * Lx
    uy_expected = -nu * (sigma0 / E) * Ly
    assert abs(res.displacements["J2"][0] - ux_expected) / ux_expected <= 1e-4
    assert abs(res.displacements["J3"][0] - ux_expected) / ux_expected <= 1e-4
    assert abs(res.displacements["J4"][1] - uy_expected) / abs(uy_expected) <= 1e-4
    s11 = res.area_stresses["A1"]["S11"]
    assert abs(s11 - sigma0) / sigma0 <= 1e-4


def _single_shell_triangle() -> StructuralModel:
    E = 200e9
    nu = 0.25
    return StructuralModel.model_validate({
        "name": "Shell stress recovery triangle",
        "materials": [{"id": "M1", "name": "Steel", "elastic_modulus": E, "shear_modulus": E / (2 * (1 + nu)), "poisson_ratio": nu, "density": 0.0}],
        "area_sections": [{"id": "S1", "material_id": "M1", "thickness": 0.2, "type": "shell"}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0]},
            {"id": "J2", "position": [2.0, 0.0, 0.0]},
            {"id": "J3", "position": [0.0, 1.0, 0.0]},
        ],
        "areas": [{"id": "A1", "joint_ids": ["J1", "J2", "J3"], "section_id": "S1"}],
    })


def test_shell_stress_recovery_returns_bending_moments_and_face_stresses() -> None:
    model = _single_shell_triangle()
    system = assemble_system(model)
    u = np.zeros(system.stiffness.shape[0])
    kappa_x, kappa_y = 0.002, 0.001
    for joint in model.joints:
        idx = system.joint_index[joint.id]
        x, y = joint.position[:2]
        u[idx * 6 + 3] = -kappa_y * y
        u[idx * 6 + 4] = kappa_x * x

    stress = area_stress_centroids(system, model, u)["A1"]
    E, nu, thickness = 200e9, 0.25, 0.2
    flexural_rigidity = E * thickness**3 / (12.0 * (1.0 - nu**2))
    expected_m11 = flexural_rigidity * (kappa_x + nu * kappa_y)
    expected_m22 = flexural_rigidity * (kappa_y + nu * kappa_x)
    assert np.isclose(stress["M11"], expected_m11, rtol=1e-12)
    assert np.isclose(stress["M22"], expected_m22, rtol=1e-12)
    assert np.isclose(stress["S11_top"], 6.0 * expected_m11 / thickness**2, rtol=1e-12)
    assert np.isclose(stress["S11_bottom"], -6.0 * expected_m11 / thickness**2, rtol=1e-12)


def test_shell_stress_recovery_returns_transverse_shear_resultants() -> None:
    model = _single_shell_triangle()
    system = assemble_system(model)
    u = np.zeros(system.stiffness.shape[0])
    gamma_xz = 0.003
    for joint in model.joints:
        idx = system.joint_index[joint.id]
        u[idx * 6 + 2] = gamma_xz * joint.position[0]

    stress = area_stress_centroids(system, model, u)["A1"]
    shear_modulus = 200e9 / (2.0 * (1.0 + 0.25))
    expected_v13 = (5.0 / 6.0) * shear_modulus * 0.2 * gamma_xz
    assert np.isclose(stress["V13"], expected_v13, rtol=1e-12)
    assert np.isclose(stress["V23"], 0.0, atol=1e-12)


def test_shell_stress_results_are_available_for_cases_and_factored_combinations() -> None:
    data = _single_shell_triangle().model_dump()
    data["restraints"] = [{"id": "FIX", "fixed": [True] * 6}]
    data["joints"][0]["restraint_id"] = "FIX"
    data["joints"][1]["restraint_id"] = "FIX"
    data["load_patterns"] = [
        {"id": "D", "name": "Dead", "type": "DEAD", "self_weight_multiplier": 0.0},
        {"id": "L", "name": "Live", "type": "LIVE", "self_weight_multiplier": 0.0},
    ]
    data["load_cases"] = [
        {"id": "D1", "name": "Dead Case", "type": "linear_static", "load_patterns": {"D": 1.0}},
        {"id": "L1", "name": "Live Case", "type": "linear_static", "load_patterns": {"L": 1.0}},
    ]
    data["joint_loads"] = [
        {"id": "DL", "joint_id": "J3", "pattern_id": "D", "values": [0.0, 0.0, -1000.0, 0.0, 0.0, 0.0]},
        {"id": "LL", "joint_id": "J3", "pattern_id": "L", "values": [0.0, 0.0, -2000.0, 0.0, 0.0, 0.0]},
    ]
    data["combinations"] = [{"id": "ULS", "name": "ULS", "factors": {"D1": 1.2, "L1": 1.6}}]
    result = linear_static_detailed(StructuralModel.model_validate(data))

    dead_stress = result.case_results["D1"]["area_stresses"]["A1"]
    live_stress = result.case_results["L1"]["area_stresses"]["A1"]
    combo_stress = result.combinations["ULS"]["area_stresses"]["A1"]
    for key in ("M11", "M22", "V13", "V23", "von_mises_top", "von_mises_bottom"):
        assert np.isclose(combo_stress[key], 1.2 * dead_stress[key] + 1.6 * live_stress[key], rtol=1e-9, atol=1e-9)


def test_nafems_fv2_style_pin_ended_beam_modal_frequencies() -> None:
    """Refined simply supported Euler-Bernoulli beam fundamental bending frequency <= 2%."""
    E = 200e9
    rho = 7850.0
    b, h = 0.2, 0.4
    A = b * h
    I = b * h**3 / 12.0
    L = 8.0
    n_el = 8

    joints = []
    for i in range(n_el + 1):
        rid = "PIN" if i == 0 else ("ROL" if i == n_el else None)
        joints.append({"id": f"J{i}", "position": [L * i / n_el, 0.0, 0.0], "restraint_id": rid})
    frames = [{"id": f"F{i}", "joint_i_id": f"J{i-1}", "joint_j_id": f"J{i}", "section_id": "R1"} for i in range(1, n_el + 1)]

    model = StructuralModel.model_validate({
        "name": "Pin-ended beam modal",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": E, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": rho}],
        "frame_sections": [{"kind": "rectangular", "id": "R1", "material_id": "S", "width": b, "height": h}],
        "restraints": [
            {"id": "PIN", "fixed": [True, True, True, True, False, False]},
            {"id": "ROL", "fixed": [False, True, True, True, False, False]},
        ],
        "joints": joints,
        "frames": frames,
    })
    res = modal_analysis_detailed(model, max_modes=6)
    # Fundamental bending mode in strong plane (1-3): f1 = (pi/2) * sqrt(EI / (rho*A*L^4))
    f1_exact_strong = (math.pi / 2.0) * math.sqrt((E * I) / (rho * A * L**4))
    # Weak plane I_weak = h*b^3/12 -> f1_weak = f1_strong / 2
    f1_exact_weak = f1_exact_strong / 2.0
    assert any(abs(f - f1_exact_weak) / f1_exact_weak <= 0.02 for f in res["frequencies"])
    assert any(abs(f - f1_exact_strong) / f1_exact_strong <= 0.02 for f in res["frequencies"])


@pytest.mark.skipif(not is_opensees_available(), reason="OpenSeesPy not installed")
def test_independent_openseespy_cantilever_and_nonlinear_hht_comparison() -> None:
    """Compare SAP-Cloud sparse solver and HHT-alpha directly against independent OpenSeesPy runs."""
    adapter = OpenSeesAdapter()
    assert adapter.capability_status()["available"] is True

    # 1. Static 6 m cantilever comparison (< 0.1%)
    L, E, I, P = 6.0, 200e9, 8e-5, 10_000.0
    width = 0.1
    height = (12.0 * I / width) ** (1.0 / 3.0)
    ops_static = adapter.run_cantilever_static(
        length=L, elastic_modulus=E, second_moment=I, area=width * height, tip_load=P
    )
    model = StructuralModel.model_validate({
        "name": "OpenSees comparison cantilever",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": E, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 0.0}],
        "frame_sections": [{"kind": "rectangular", "id": "R1", "material_id": "S", "width": width, "height": height}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [L, 0.0, 0.0]},
        ],
        "frames": [{"id": "F1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "R1"}],
        "load_patterns": [{"id": "L", "name": "Tip", "type": "OTHER", "self_weight_multiplier": 0.0}],
        "joint_loads": [{"id": "JL", "joint_id": "J2", "pattern_id": "L", "values": [0.0, 0.0, -P, 0.0, 0.0, 0.0]}],
    })
    sap_static = linear_static_detailed(model)
    sap_disp = abs(sap_static.displacements["J2"][2])
    sap_mom = abs(sap_static.reactions["J1"][4])
    assert abs(sap_disp - ops_static["tip_displacement"]) / ops_static["tip_displacement"] < 1e-3
    assert abs(sap_mom - ops_static["fixed_end_moment"]) / ops_static["fixed_end_moment"] < 1e-3

    # 2. Nonlinear bilinear SDOF HHT-alpha comparison (<= 3%)
    m = 1000.0
    k0 = 40_000.0
    fy = 1200.0
    b = 0.05
    c = 2.0 * 0.02 * math.sqrt(k0 * m)
    dt = 0.005
    t = np.arange(int(round(2.5 / dt)) + 1) * dt
    f_vals = 2500.0 * np.sin(4.0 * t)

    ops_hht = adapter.run_sdof_hht_comparison(
        mass=m, stiffness=k0, damping=c, yield_force=fy, post_yield_ratio=b, f_hist=f_vals, dt=dt, alpha_os=0.9
    )

    mat = BilinearSDOFRestoring(k0=k0, fy=fy, b=b)

    def restoring(u_vec: np.ndarray, _is_trial: bool):
        f_v, k_t = mat.trial(float(u_vec[0]), 0.0, 0.0)
        return np.array([f_v]), np.array([[k_t]])

    sap_hht = hht_alpha_integrate(
        [[m]], [[c]], [[k0]], f_vals[:, None], dt=dt, alpha_os=0.9,
        nonlinear_restoring=restoring,
        nonlinear_commit=mat.commit,
        nonlinear_revert=mat.revert,
    )
    sap_peak = float(np.max(np.abs(sap_hht["u"][:, 0])))
    ops_peak = ops_hht["peak_displacement"]
    assert abs(sap_peak - ops_peak) / ops_peak <= 0.03

"""Milestone M3 analytical verification benchmarks for nonlinear static pushover, state commit/revert, buckling, and OpenSees gate."""

import math

import pytest

from app.nonlinear import (
    BilinearHingeState,
    corotational_cantilever_analysis,
    euler_buckling_factor,
    nonlinear_static_cantilever_pushover,
)
from app.opensees_adapter import OpenSeesAdapter, is_opensees_available
from sap_cloud_shared import StructuralModel


def test_cantilever_plastic_limit_load_benchmark() -> None:
    """Master prompt §10.3: M_p = 2760 kN·m, L = 3.0 m -> H_u = 920 kN computed via Newton-Raphson."""
    length = 3.0
    m_p = 2_760_000.0  # N·m
    ei = 200e9 * 1.2e-3
    result = nonlinear_static_cantilever_pushover(
        length=length,
        ei=ei,
        m_p=m_p,
        target_disp=0.12,
        n_steps=24,
        post_yield_ratio=1e-4,
    )
    assert result["converged"] is True
    assert any(result["hinge_yielded"])
    expected_hu = m_p / length  # 920,000 N
    computed_hu = result["peak_base_shear"]
    assert abs(computed_hu - expected_hu) / expected_hu <= 0.01
    assert result["final_plastic_rotation"] > 0.0


def test_hinge_state_trial_commit_revert_integrity() -> None:
    hinge = BilinearHingeState(k_e=1e8, m_p=1e6, post_yield_ratio=0.05)
    # Yielding trial update must NOT mutate committed state
    m_trial, k_tan, trial_state = hinge.trial_update(0.02)
    assert m_trial > 1e6
    assert k_tan == pytest.approx(0.05 * 1e8)
    assert hinge.theta_p == 0.0
    assert hinge.moment == 0.0

    # Explicit revert preserves zero committed state
    reverted = hinge.revert()
    assert reverted == (0.0, 0.0)
    assert hinge.theta_p == 0.0

    # Explicit commit persists plastic rotation
    hinge.commit(trial_state)
    assert hinge.theta_p > 0.0
    assert hinge.moment == pytest.approx(m_trial)


def test_euler_buckling_fixed_free_column() -> None:
    """Euler buckling P_cr = pi^2 * E * I / (4 * L^2) for a fixed-free column within 2%."""
    E = 200e9
    b, h = 0.2, 0.2
    I = b * h**3 / 12.0
    L = 5.0
    p_ref = 100_000.0
    # Use 4 elements for accurate cubic geometric-stiffness discretization
    n_el = 4
    joints = [
        {"id": "J0", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"}
    ] + [
        {"id": f"J{i}", "position": [0.0, 0.0, L * i / n_el]} for i in range(1, n_el + 1)
    ]
    frames = [
        {"id": f"C{i}", "joint_i_id": f"J{i-1}", "joint_j_id": f"J{i}", "section_id": "SQ"}
        for i in range(1, n_el + 1)
    ]
    model = StructuralModel.model_validate({
        "name": "Euler buckling column",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": E, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 0.0}],
        "frame_sections": [{"kind": "rectangular", "id": "SQ", "material_id": "S", "width": b, "height": h}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": joints,
        "frames": frames,
        "load_patterns": [{"id": "AX", "name": "Axial", "type": "DEAD", "self_weight_multiplier": 0.0}],
        "joint_loads": [{"id": "JL1", "joint_id": f"J{n_el}", "pattern_id": "AX", "values": [0.0, 0.0, -p_ref, 0.0, 0.0, 0.0]}],
    })
    res = euler_buckling_factor(model, load_factor=1.0)
    p_cr_num = res["critical_load_factor"] * p_ref
    p_cr_exact = (math.pi**2 * E * I) / (4.0 * L**2)
    assert abs(p_cr_num - p_cr_exact) / p_cr_exact <= 0.02


def test_opensees_adapter_reports_unavailable_explicitly() -> None:
    adapter = OpenSeesAdapter()
    status = adapter.capability_status()
    assert status["engine"] == "openseespy"
    if not is_opensees_available():
        assert status["available"] is False
        with pytest.raises(RuntimeError, match="unavailable"):
            adapter.run_nonlinear_time_history()


def test_corotational_large_rotation_cantilever_exhibits_axial_shortening_and_stiffening() -> None:
    """For PL^2/(EI) = 4.0, large-rotation Elastica gives u_y/L ~ -0.665 vs linear -1.333, with u_x < 0."""
    L = 10.0
    EI = 1.0e6
    EA = 1.0e9
    P = -4.0 * EI / (L ** 2)  # dimensionless load factor k = PL^2/(EI) = 4.0
    res = corotational_cantilever_analysis(length=L, ea=EA, ei=EI, tip_load_y=P, n_elements=12, n_steps=12)
    assert res["converged"] is True
    # Axial shortening u_x must be negative and non-trivial
    assert res["tip_ux_m"] < -1.0
    # Geometric stiffening: large-rotation |u_y| is substantially smaller than linear |u_y|
    assert abs(res["tip_uy_m"]) < abs(res["linear_uy_m"]) * 0.6
    # Published Elastica reference at PL^2/(EI) = 4.0: |u_y|/L ~ 0.665 (within 2%)
    assert abs(abs(res["tip_uy_m"]) / L - 0.665) / 0.665 <= 0.02

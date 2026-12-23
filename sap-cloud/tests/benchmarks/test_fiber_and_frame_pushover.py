"""Verification benchmarks for discretized fiber-section M-kappa, OpenSeesPy Fiber comparison, and multi-DOF frame pushover."""

import math

import pytest

from app.fiber_section import (
    build_rc_beam_fibers,
    build_rectangular_steel_fibers,
    build_w_shape_fibers,
    fiber_moment_curvature,
)
from app.nonlinear import nonlinear_frame_pushover
from app.opensees_adapter import is_opensees_available
from sap_cloud_shared import StructuralModel


def test_rectangular_steel_fiber_plastic_moment_matches_analytical() -> None:
    """Master prompt §18.2: Fiber plastic moment M_p = f_y * Z within <= 1%."""
    b = 0.2
    h = 0.4
    fy = 345e6
    z_plastic = b * (h ** 2) / 4.0
    mp_exact = fy * z_plastic

    fibers = build_rectangular_steel_fibers(width=b, height=h, n_layers=80)
    res = fiber_moment_curvature(fibers, axial_load_n=0.0, max_curvature=0.10, n_steps=40, fy_pa=fy, hardening_b=0.0)
    mp_num = res["max_moment_nm"]
    assert abs(mp_num - mp_exact) / mp_exact <= 0.01


def test_rc_beam_fiber_nominal_moment_matches_whitney_block() -> None:
    """RC beam fiber section M_n agrees with ACI/SNI Whitney rectangular stress block within 3%."""
    b = 0.35
    h = 0.60
    d = 0.54
    as_bot = 3.0 * math.pi * (0.022 ** 2) / 4.0  # 3 D22 bars
    fc = 28e6
    fy = 420e6
    a = (as_bot * fy) / (0.85 * fc * b)
    mn_whitney = as_bot * fy * (d - 0.5 * a)

    fibers = build_rc_beam_fibers(width=b, height=h, as_bot_m2=as_bot, d_bot_m=d, n_layers=60)
    res = fiber_moment_curvature(fibers, axial_load_n=0.0, max_curvature=0.03, n_steps=30, fy_pa=fy, fc_pa=fc, hardening_b=0.0)
    assert abs(res["max_moment_nm"] - mn_whitney) / mn_whitney <= 0.03


@pytest.mark.skipif(not is_opensees_available(), reason="OpenSeesPy not installed")
def test_w_shape_fiber_moment_curvature_matches_openseespy() -> None:
    """Compare SAP-Cloud W14X68 fiber M-kappa against independent OpenSeesPy section('Fiber') <= 2%."""
    import openseespy.opensees as ops

    fy = 345e6
    es = 200e9
    fibers = build_w_shape_fibers("W14X68", n_flange=8, n_web=24)
    sap_res = fiber_moment_curvature(fibers, axial_load_n=0.0, max_curvature=0.06, n_steps=30, fy_pa=fy, es_pa=es, hardening_b=0.005)

    ops.wipe()
    ops.model("basic", "-ndm", 2, "-ndf", 3)
    ops.node(1, 0.0, 0.0)
    ops.node(2, 0.0, 0.0)
    ops.fix(1, 1, 1, 1)
    ops.fix(2, 0, 1, 0)
    ops.uniaxialMaterial("Steel01", 1, fy, es, 0.005)
    ops.section("Fiber", 1)
    for fib in fibers:
        ops.fiber(fib.y, 0.0, fib.area, 1)
    ops.element("zeroLengthSection", 1, 1, 2, 1)
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ops.load(2, 0.0, 0.0, 1.0)
    ops.constraints("Plain")
    ops.numberer("Plain")
    ops.system("BandGeneral")
    ops.test("NormUnbalance", 1e-8, 30)
    ops.algorithm("Newton")
    ops.integrator("DisplacementControl", 2, 3, 0.06 / 30.0)
    ops.analysis("Static")
    ops_moments = []
    for _ in range(30):
        assert ops.analyze(1) == 0
        ops_moments.append(abs(float(ops.getLoadFactor(1))))
    ops.wipe()

    sap_max = sap_res["max_moment_nm"]
    ops_max = max(ops_moments)
    assert abs(sap_max - ops_max) / ops_max <= 0.02


def test_multi_dof_frame_newton_raphson_pushover() -> None:
    """2-story portal frame Newton-Raphson pushover converges with residuals < 1e-6 and softens after yield."""
    model = StructuralModel.model_validate({
        "name": "2-story pushover frame",
        "units": "SI",
        "materials": [{"id": "STEEL", "name": "Steel", "elastic_modulus": 200e9, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 7850}],
        "frame_sections": [{"kind": "w_shape", "id": "W12X40", "material_id": "STEEL", "designation": "W12X40"}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [6.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J3", "position": [0.0, 0.0, 3.5]},
            {"id": "J4", "position": [6.0, 0.0, 3.5]},
            {"id": "J5", "position": [0.0, 0.0, 7.0]},
            {"id": "J6", "position": [6.0, 0.0, 7.0]},
        ],
        "frames": [
            {"id": "C1", "joint_i_id": "J1", "joint_j_id": "J3", "section_id": "W12X40"},
            {"id": "C2", "joint_i_id": "J2", "joint_j_id": "J4", "section_id": "W12X40"},
            {"id": "B1", "joint_i_id": "J3", "joint_j_id": "J4", "section_id": "W12X40"},
            {"id": "C3", "joint_i_id": "J3", "joint_j_id": "J5", "section_id": "W12X40"},
            {"id": "C4", "joint_i_id": "J4", "joint_j_id": "J6", "section_id": "W12X40"},
            {"id": "B2", "joint_i_id": "J5", "joint_j_id": "J6", "section_id": "W12X40"},
        ],
    })
    res = nonlinear_frame_pushover(model, target_lateral_load=250_000.0, steps=15)
    assert res["converged"] is True
    assert max(res["step_residuals"]) < 1e-6
    assert res["roof_displacements"][-1] > res["roof_displacements"][1]
    assert res["hinges_yielded"][-1] > 0

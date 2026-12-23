"""Verification benchmarks for the 3D corotational Euler-Bernoulli frame formulation (REQ-008)."""

import math

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.analysis import linear_static_detailed
from app.main import app
from app.nonlinear import (
    _corotational_3d_element_internal,
    _so3_exp,
    corotational_frame_analysis,
)
from app.opensees_adapter import is_opensees_available
from sap_cloud_shared import StructuralModel


def _cantilever_3d_model(
    length: float = 4.0,
    n_elements: int = 8,
    width: float = 0.1,
    height: float = 0.2,
    e_mod: float = 200e9,
    g_mod: float = 77e9,
    tip_load: list[float] | None = None,
) -> StructuralModel:
    if tip_load is None:
        tip_load = [0.0, 0.0, -1000.0, 0.0, 0.0, 0.0]
    joints = []
    for i in range(n_elements + 1):
        j: dict = {"id": f"J{i}", "position": [i * length / n_elements, 0.0, 0.0]}
        if i == 0:
            j["restraint_id"] = "FIX"
        joints.append(j)
    frames = [
        {"id": f"F{i}", "joint_i_id": f"J{i}", "joint_j_id": f"J{i+1}", "section_id": "R1"}
        for i in range(n_elements)
    ]
    return StructuralModel.model_validate({
        "name": "3D Corotational Cantilever",
        "units": "SI",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": e_mod, "shear_modulus": g_mod, "poisson_ratio": 0.3, "density": 0.0}],
        "frame_sections": [{"kind": "rectangular", "id": "R1", "material_id": "S", "width": width, "height": height}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": joints,
        "frames": frames,
        "load_patterns": [{"id": "L", "name": "Tip", "type": "OTHER", "self_weight_multiplier": 0.0}],
        "joint_loads": [{"id": "JL", "joint_id": f"J{n_elements}", "pattern_id": "L", "values": tip_load}],
    })


def test_corotational_3d_rigid_body_invariance() -> None:
    """Arbitrary finite 3D rigid-body translation and SO(3) rotation produce zero internal forces."""
    x_a = np.array([0.0, 0.0, 0.0])
    x_b = np.array([3.0, 0.0, 0.0])
    R0 = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 1.0], [0.0, -1.0, 0.0]])
    L0 = 3.0

    axis = np.array([1.0, 2.0, 3.0])
    axis = axis / np.linalg.norm(axis)
    R_rigid = _so3_exp(axis * (math.pi / 3.0))
    t_rigid = np.array([10.0, -5.0, 7.0])

    u_a = t_rigid
    u_b = (R_rigid @ (x_b - x_a)) + t_rigid - (x_b - x_a)
    f_int, u_l, _B = _corotational_3d_element_internal(
        x_a, x_b, u_a, u_b, R_rigid, R_rigid, R0, L0,
        ea=1e9, gj=1e7, ei_y=1e7, ei_z=2e7,
    )
    assert np.linalg.norm(u_l) < 1e-12
    assert np.linalg.norm(f_int) < 1e-6


def test_corotational_3d_matches_linear_small_load() -> None:
    """At small loads, 3D corotational tip displacement matches linear static within 0.5%."""
    model = _cantilever_3d_model(length=4.0, n_elements=6, tip_load=[0.0, 500.0, -1000.0, 200.0, 0.0, 0.0])
    lin = linear_static_detailed(model)
    cor = corotational_frame_analysis(model, n_steps=4, tol=1e-7)
    assert cor["converged"] is True
    assert cor["max_step_residual"] <= 1e-7

    d_lin = np.array(lin.displacements["J6"][:3])
    d_cor = np.array(cor["displacements"]["J6"][:3])
    assert np.linalg.norm(d_cor - d_lin) / np.linalg.norm(d_lin) < 0.005


def test_corotational_3d_large_rotation_elastica_and_shortening() -> None:
    """Large vertical tip load PL^2/(EI) = 4.0 matches Elastica |u_z|/L ~ 0.665 within 2% and shortens u_x < 0."""
    L = 4.0
    b = 0.05
    h = 0.10
    E = 200e9
    I = b * h**3 / 12.0
    P = 4.0 * E * I / (L * L)

    model = _cantilever_3d_model(length=L, n_elements=10, width=b, height=h, e_mod=E, tip_load=[0.0, 0.0, -P, 0.0, 0.0, 0.0])
    res = corotational_frame_analysis(model, n_steps=12, tol=1e-7)
    assert res["converged"] is True
    assert res["max_step_residual"] <= 1e-6

    ux, _uy, uz = res["displacements"]["J10"][:3]
    assert ux < -0.25 * L  # significant geometric axial shortening
    assert abs(abs(uz) / L - 0.665) / 0.665 < 0.02
    # Strictly stiffer than small-deflection Euler-Bernoulli theory
    lin_uz = P * (L ** 3) / (3.0 * E * I)
    assert abs(uz) < lin_uz


@pytest.mark.skipif(not is_opensees_available(), reason="OpenSeesPy not installed")
def test_corotational_3d_biaxial_matches_openseespy() -> None:
    """Compare 3D corotational cantilever under biaxial large loads against OpenSeesPy geomTransf Corotational."""
    import openseespy.opensees as ops

    L = 4.0
    n_el = 8
    b = 0.08
    h = 0.14
    E = 200e9
    G = 77e9
    A = b * h
    Iz_loc = b * h**3 / 12.0  # bending in 1-3 plane (z deflection)
    Iy_loc = h * b**3 / 12.0  # bending in 1-2 plane (y deflection)
    a_max, a_min = max(b, h), min(b, h)
    J = a_max * a_min**3 * (1.0 / 3.0 - 0.21 * (a_min / a_max) * (1.0 - (a_min / a_max) ** 4 / 12.0))

    # Moderate-to-large biaxial tip load
    Py = 0.4 * E * Iy_loc / (L * L)
    Pz = -1.2 * E * Iz_loc / (L * L)
    Tx = 0.05 * E * Iz_loc / L

    model = _cantilever_3d_model(
        length=L,
        n_elements=n_el,
        width=b,
        height=h,
        e_mod=E,
        g_mod=G,
        tip_load=[0.0, Py, Pz, Tx, 0.0, 0.0],
    )
    sap_res = corotational_frame_analysis(model, n_steps=10, tol=1e-7)
    assert sap_res["converged"] is True

    ops.wipe()
    ops.model("basic", "-ndm", 3, "-ndf", 6)
    for i in range(n_el + 1):
        ops.node(i + 1, i * L / n_el, 0.0, 0.0)
    ops.fix(1, 1, 1, 1, 1, 1, 1)
    ops.geomTransf("Corotational", 1, 0.0, 0.0, 1.0)
    for i in range(n_el):
        ops.element("elasticBeamColumn", i + 1, i + 1, i + 2, A, E, G, J, Iz_loc, Iy_loc, 1)
    ops.timeSeries("Linear", 1)
    ops.pattern("Plain", 1, 1)
    ops.load(n_el + 1, 0.0, Py, Pz, Tx, 0.0, 0.0)
    ops.constraints("Plain")
    ops.numberer("Plain")
    ops.system("BandGeneral")
    ops.test("NormUnbalance", 1e-6, 30)
    ops.algorithm("Newton")
    ops.integrator("LoadControl", 0.1)
    ops.analysis("Static")
    assert ops.analyze(10) == 0
    ops_disp = np.array([ops.nodeDisp(n_el + 1, k) for k in (1, 2, 3)], dtype=float)
    ops.wipe()

    sap_disp = np.array(sap_res["displacements"][f"J{n_el}"][:3], dtype=float)
    rel_err = np.linalg.norm(sap_disp - ops_disp) / np.linalg.norm(ops_disp)
    assert rel_err < 0.02


def test_corotational_3d_api_endpoint() -> None:
    """POST /analysis/corotational-3d returns converged 3D displacements."""
    model = _cantilever_3d_model(length=3.0, n_elements=4, tip_load=[0.0, 200.0, -500.0, 0.0, 0.0, 0.0])
    client = TestClient(app)
    resp = client.post("/analysis/corotational-3d", json={"model": model.model_dump(), "n_steps": 4})
    assert resp.status_code == 200
    body = resp.json()
    assert body["converged"] is True
    assert body["solver_version"] == "corotational-3d-v1"
    assert "J4" in body["displacements"]

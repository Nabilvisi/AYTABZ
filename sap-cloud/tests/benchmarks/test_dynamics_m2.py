"""Milestone M2 analytical verification benchmarks for modal diagnostics and Newmark time history."""

import math

import numpy as np
import pytest

from app.analysis import modal_analysis_detailed
from app.dynamics import linear_time_history, rayleigh_coefficients, solve_newmark_matrices
from sap_cloud_shared import StructuralModel


def _peak_indices(y: np.ndarray) -> list[int]:
    return [i for i in range(1, len(y) - 1) if y[i] > y[i - 1] and y[i] >= y[i + 1]]


def test_sdof_undamped_free_vibration_period_and_energy() -> None:
    m = 1000.0
    k = 40_000.0  # omega = sqrt(40) = 6.324555 rad/s, T = 0.993459 s
    omega = math.sqrt(k / m)
    t_exact = 2.0 * math.pi / omega
    dt = 0.002
    n_steps = int(round(5.0 * t_exact / dt)) + 1
    f_hist = np.zeros((n_steps, 1))

    sol = solve_newmark_matrices(
        M=[[m]],
        C=[[0.0]],
        K=[[k]],
        F_hist=f_hist,
        dt=dt,
        u0=np.array([0.05]),
        v0=np.array([0.0]),
        beta=0.25,
        gamma=0.50,
    )
    u = sol["u"][:, 0]
    peaks = _peak_indices(u)
    assert len(peaks) >= 3
    t_num = (sol["times"][peaks[2]] - sol["times"][peaks[0]]) / 2.0
    assert abs(t_num - t_exact) / t_exact <= 0.01
    assert sol["max_relative_balance_error"] <= 0.01


def test_sdof_damped_free_vibration_log_decrement_and_energy() -> None:
    m = 500.0
    k = 20_000.0
    xi = 0.05
    omega = math.sqrt(k / m)
    c = 2.0 * xi * math.sqrt(k * m)
    dt = 0.002
    n_steps = int(round(4.0 / dt)) + 1
    sol = solve_newmark_matrices(
        M=[[m]],
        C=[[c]],
        K=[[k]],
        F_hist=np.zeros((n_steps, 1)),
        dt=dt,
        u0=np.array([0.1]),
        v0=np.array([0.0]),
    )
    u = sol["u"][:, 0]
    peaks = _peak_indices(u)
    assert len(peaks) >= 3
    delta_num = math.log(u[peaks[0]] / u[peaks[2]]) / 2.0
    delta_exact = 2.0 * math.pi * xi / math.sqrt(1.0 - xi * xi)
    assert abs(delta_num - delta_exact) / delta_exact <= 0.01
    assert sol["max_relative_balance_error"] <= 0.01


def test_sdof_harmonic_response_amplitude() -> None:
    m = 100.0
    k = 10_000.0  # omega_n = 10 rad/s
    xi = 0.05
    c = 2.0 * xi * math.sqrt(k * m)
    omega_f = 7.0
    f0 = 500.0
    dt = 0.005
    t = np.arange(int(round(25.0 / dt)) + 1) * dt
    f_hist = (f0 * np.sin(omega_f * t))[:, None]

    sol = solve_newmark_matrices(M=[[m]], C=[[c]], K=[[k]], F_hist=f_hist, dt=dt)
    # Last 30% of record is steady-state
    steady = sol["u"][int(0.7 * len(t)):, 0]
    amp_num = float(np.max(np.abs(steady)))
    amp_exact = f0 / math.sqrt((k - m * omega_f**2) ** 2 + (c * omega_f) ** 2)
    assert abs(amp_num - amp_exact) / amp_exact <= 0.01


def test_newmark_second_order_timestep_refinement() -> None:
    m = 1.0
    k = (2.0 * math.pi) ** 2  # T = 1.0 s exactly
    u0 = 1.0
    t_end = 1.5
    errors = []
    for dt in (0.04, 0.02, 0.01):
        n_steps = int(round(t_end / dt)) + 1
        sol = solve_newmark_matrices(
            M=[[m]],
            C=[[0.0]],
            K=[[k]],
            F_hist=np.zeros((n_steps, 1)),
            dt=dt,
            u0=np.array([u0]),
            v0=np.array([0.0]),
        )
        u_exact = u0 * np.cos(2.0 * math.pi * sol["times"])
        errors.append(float(np.max(np.abs(sol["u"][:, 0] - u_exact))))
    # Halving dt should reduce error by ~4x (O(dt^2))
    assert errors[0] / errors[1] > 3.5
    assert errors[1] / errors[2] > 3.5


def test_two_dof_shear_building_eigenfrequencies_and_diagnostics() -> None:
    # Two-story shear frame via exact stiffness/mass matrices check
    m = 1000.0
    k = 100_000.0
    # Analytical 2-DOF shear building: omega^2 = k/m * (3 +/- sqrt(5)) / 2
    M = np.array([[m, 0.0], [0.0, m]])
    K = np.array([[2.0 * k, -k], [-k, k]])
    from scipy.linalg import eigh
    w2_num, phi = eigh(K, M)
    f_num = np.sqrt(w2_num) / (2.0 * math.pi)
    f_exact = np.sqrt((k / m) * np.array([(3.0 - math.sqrt(5.0)) / 2.0, (3.0 + math.sqrt(5.0)) / 2.0])) / (2.0 * math.pi)
    assert np.all(np.abs(f_num - f_exact) / f_exact < 1e-10)

    # Full 3D model modal diagnostics check on repeated-eigenvalue square cantilever
    E = 200e9
    b = 0.2
    L = 4.0
    tip_mass = 500.0
    model = StructuralModel.model_validate({
        "name": "Symmetric 3D cantilever",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": E, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 1e-6}],
        "frame_sections": [{"kind": "rectangular", "id": "SQ", "material_id": "S", "width": b, "height": b}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [0.0, 0.0, L], "mass": [tip_mass, tip_mass, tip_mass]},
        ],
        "frames": [{"id": "C1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "SQ"}],
    })
    res = modal_analysis_detailed(model, max_modes=4)
    assert res["mass_formulation"] == "lumped"
    assert res["max_eigenpair_residual"] < 1e-8
    assert res["max_orthogonality_error"] < 1e-8
    assert len(res["frequencies"]) >= 2
    # Repeated eigenvalue check for square symmetric cantilever
    assert abs(res["frequencies"][0] - res["frequencies"][1]) / res["frequencies"][0] < 1e-5
    # Verify exact analytical tip frequency: f = sqrt(3EI/(mL^3)) / (2*pi)
    I = b**4 / 12.0
    f_exact_cant = math.sqrt(3.0 * E * I / (tip_mass * L**3)) / (2.0 * math.pi)
    assert abs(res["frequencies"][0] - f_exact_cant) / f_exact_cant <= 0.02


def test_rayleigh_coefficients_and_model_time_history_api() -> None:
    alpha_m, beta_k = rayleigh_coefficients(5.0, 20.0, 0.05, 0.05)
    for w in (5.0, 20.0):
        xi_check = 0.5 * (alpha_m / w + beta_k * w)
        assert abs(xi_check - 0.05) < 1e-10

    model = StructuralModel.model_validate({
        "name": "Portal frame dynamic",
        "materials": [{"id": "S", "name": "Steel", "elastic_modulus": 200e9, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 7850}],
        "frame_sections": [{"kind": "w_shape", "id": "W12X40", "material_id": "S", "designation": "W12X40"}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [6.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J3", "position": [0.0, 0.0, 3.5]},
            {"id": "J4", "position": [6.0, 0.0, 3.5]},
        ],
        "frames": [
            {"id": "C1", "joint_i_id": "J1", "joint_j_id": "J3", "section_id": "W12X40"},
            {"id": "C2", "joint_i_id": "J2", "joint_j_id": "J4", "section_id": "W12X40"},
            {"id": "B1", "joint_i_id": "J3", "joint_j_id": "J4", "section_id": "W12X40"},
        ],
    })
    res = linear_time_history(model, dt=0.01, duration_s=1.0, damping_ratio=0.05)
    assert res.peak_displacement_m > 0.0
    assert res.max_energy_balance_error <= 0.01
    assert res.solver_version == "newmark-sparse-v1"
    assert len(res.model_hash) == 64

    with pytest.raises(ValueError):
        solve_newmark_matrices([[1.0]], [[0.0]], [[10.0]], np.zeros((10, 1)), dt=-0.01)

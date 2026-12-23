"""Milestone M4 analytical verification benchmarks for HHT-alpha, steady-state FRF, and PSD analysis."""

import math

import numpy as np
import pytest

from app.dynamics import (
    BilinearSDOFRestoring,
    hht_alpha_integrate,
    hht_alt_to_opensees,
    hht_opensees_to_alt,
    hht_parameters,
    solve_newmark_matrices,
)
from app.frequency import psd_analysis, psd_multi_input_matrix, solve_frf_matrices, steady_state_frf
from sap_cloud_shared import StructuralModel


def test_hht_alpha_convention_mapping_and_validation() -> None:
    assert hht_alt_to_opensees(0.0) == pytest.approx(1.0)
    assert hht_alt_to_opensees(-0.1) == pytest.approx(0.9)
    assert hht_alt_to_opensees(-1.0 / 3.0) == pytest.approx(2.0 / 3.0)

    assert hht_opensees_to_alt(1.0) == pytest.approx(0.0)
    assert hht_opensees_to_alt(0.9) == pytest.approx(-0.1)
    assert hht_opensees_to_alt(2.0 / 3.0) == pytest.approx(-1.0 / 3.0)

    gamma, beta = hht_parameters(1.0)
    assert gamma == pytest.approx(0.5)
    assert beta == pytest.approx(0.25)

    with pytest.raises(ValueError):
        hht_parameters(0.5)
    with pytest.raises(ValueError):
        hht_parameters(1.1)
    with pytest.raises(ValueError):
        hht_alt_to_opensees(-0.5)
    with pytest.raises(ValueError):
        hht_alt_to_opensees(0.1)


def test_hht_alpha_one_matches_newmark_average_acceleration() -> None:
    m, k, c = 200.0, 8000.0, 80.0
    dt = 0.005
    t = np.arange(401) * dt
    f_hist = (1000.0 * np.sin(5.0 * t))[:, None]

    nm = solve_newmark_matrices([[m]], [[c]], [[k]], f_hist, dt=dt, u0=np.array([0.01]), v0=np.array([0.0]))
    hht = hht_alpha_integrate([[m]], [[c]], [[k]], f_hist, dt=dt, alpha_os=1.0, u0=np.array([0.01]), v0=np.array([0.0]))
    assert np.max(np.abs(hht["u"] - nm["u"])) < 1e-10
    assert hht["alpha_alt"] == pytest.approx(0.0)


def test_hht_alpha_nonlinear_sdof_hysteresis_and_refinement() -> None:
    m = 1000.0
    k0 = 40_000.0
    fy = 1200.0  # yields at u = 0.03 m
    c = 2.0 * 0.02 * math.sqrt(k0 * m)
    t_end = 3.0

    peaks = []
    for dt in (0.01, 0.005):
        t = np.arange(int(round(t_end / dt)) + 1) * dt
        f_hist = (2500.0 * np.sin(4.0 * t))[:, None]
        mat = BilinearSDOFRestoring(k0=k0, fy=fy, b=0.05)

        def restoring(u_vec: np.ndarray, _is_trial: bool):
            f_val, k_tan = mat.trial(float(u_vec[0]), 0.0, 0.0)
            return np.array([f_val]), np.array([[k_tan]])

        sol = hht_alpha_integrate(
            [[m]], [[c]], [[k0]], f_hist, dt=dt, alpha_os=0.9,
            nonlinear_restoring=restoring,
            nonlinear_commit=mat.commit,
            nonlinear_revert=mat.revert,
        )
        assert mat.hysteretic_energy > 0.0
        assert abs(sol["u"][-1, 0]) > 0.0 or abs(mat.u_p) > 0.0
        assert sol["max_relative_balance_error"] <= 0.05
        peaks.append(float(np.max(np.abs(sol["u"][:, 0]))))

    # Time-step refinement stability: halving dt changes peak by < 2%
    assert abs(peaks[0] - peaks[1]) / peaks[1] < 0.02


def test_steady_state_frf_matches_analytical_sdof_transfer_function() -> None:
    m = 50.0
    k = 5000.0  # f_n = 1.5915 Hz
    xi = 0.05
    c = 2.0 * xi * math.sqrt(k * m)
    f_amp = 200.0
    freqs = np.linspace(0.2, 5.0, 60)

    u_num = solve_frf_matrices([[m]], [[c]], [[k]], np.array([f_amp]), freqs)[:, 0]
    omega = 2.0 * np.pi * freqs
    u_exact = f_amp / (k - m * omega**2 + 1j * c * omega)
    assert np.max(np.abs(np.abs(u_num) - np.abs(u_exact)) / np.abs(u_exact)) <= 0.01
    assert np.max(np.abs(np.angle(u_num) - np.angle(u_exact))) <= 0.01


def test_sdof_white_noise_psd_rms_and_correlated_cross_spectrum() -> None:
    # Analytical white-noise SDOF integral: int_0^inf |H(f)|^2 S0 df = S0 / (4 * k * c)
    # where H(f) = 1 / (k - m*(2*pi*f)^2 + i*c*(2*pi*f))
    m = 100.0
    k = 40_000.0  # omega_n = 20 rad/s, f_n = 3.183 Hz
    xi = 0.05
    c = 2.0 * xi * math.sqrt(k * m)
    s0 = 1000.0
    freqs = np.linspace(0.0, 20.0, 4000)
    h = 1.0 / (k - m * (2.0 * np.pi * freqs) ** 2 + 1j * c * (2.0 * np.pi * freqs))
    sy = (np.abs(h) ** 2) * s0
    rms_num = math.sqrt(float(np.trapezoid(sy, freqs)))
    rms_exact = math.sqrt(s0 / (4.0 * k * c))
    assert abs(rms_num - rms_exact) / rms_exact <= 0.01

    # Correlated 2-input cross-spectral formulation must differ from uncorrelated sum
    n_f = 50
    f_arr = np.linspace(0.5, 10.0, n_f)
    H = np.tile(np.array([[1.0 + 0.2j, 0.8 - 0.1j]]), (n_f, 1))
    Sx_uncorr = np.tile(np.array([[1.0, 0.0], [0.0, 1.0]], dtype=complex), (n_f, 1, 1))
    Sx_corr = np.tile(np.array([[1.0, 0.7], [0.7, 1.0]], dtype=complex), (n_f, 1, 1))
    rms_uncorr = psd_multi_input_matrix(H, Sx_uncorr, f_arr)["rms"]
    rms_corr = psd_multi_input_matrix(H, Sx_corr, f_arr)["rms"]
    assert rms_corr > rms_uncorr


def test_model_steady_state_and_psd_endpoints_work() -> None:
    model = StructuralModel.model_validate({
        "name": "Portal FRF/PSD",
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
    frf = steady_state_frf(model, freq_min_hz=0.5, freq_max_hz=15.0, n_points=60, damping_ratio=0.05)
    assert frf.peak_magnitude > 0.0
    assert 0.5 <= frf.resonance_frequency_hz <= 15.0
    assert len(frf.model_hash) == 64

    psd = psd_analysis(model, freq_min_hz=0.5, freq_max_hz=15.0, n_points=60, input_psd_value=1000.0, damping_ratio=0.05)
    assert psd.rms_response > 0.0
    assert len(psd.output_psd) == 60

from __future__ import annotations

from typing import Any, Callable

import numpy as np
from pydantic import BaseModel, ConfigDict
from scipy import sparse as sp
from scipy.sparse.linalg import spsolve

from .dynamics import assemble_rayleigh_damping, rayleigh_coefficients
from .fea_kernel import (
    assemble_system,
    compute_model_hash,
    solve_modal,
    utc_timestamp_now,
)
from sap_cloud_shared import StructuralModel

FRF_SOLVER_VERSION = "frf-sparse-complex-v1"
PSD_SOLVER_VERSION = "psd-frf-v1"


def solve_frf_matrices(
    M: np.ndarray | sp.spmatrix,
    C: np.ndarray | sp.spmatrix,
    K: np.ndarray | sp.spmatrix,
    F_amp: np.ndarray,
    freqs_hz: np.ndarray,
) -> np.ndarray:
    """Solve (K + i*omega*C - omega^2*M) * U(omega) = F_amp across frequencies in Hz."""
    m_sp = (M.tocsc() if sp.issparse(M) else sp.csc_matrix(np.atleast_2d(np.asarray(M, dtype=float)))).astype(complex)
    c_sp = (C.tocsc() if sp.issparse(C) else sp.csc_matrix(np.atleast_2d(np.asarray(C, dtype=float)))).astype(complex)
    k_sp = (K.tocsc() if sp.issparse(K) else sp.csc_matrix(np.atleast_2d(np.asarray(K, dtype=float)))).astype(complex)
    f_vec = np.asarray(F_amp, dtype=complex).reshape(k_sp.shape[0])
    freqs = np.asarray(freqs_hz, dtype=float)
    if freqs.size < 1 or np.any(freqs < 0.0):
        raise ValueError("freqs_hz must be non-empty and non-negative.")

    out = np.zeros((freqs.size, k_sp.shape[0]), dtype=complex)
    for idx, f_hz in enumerate(freqs):
        omega = 2.0 * np.pi * float(f_hz)
        dyn = (k_sp + 1j * omega * c_sp - (omega * omega) * m_sp).tocsc()
        sol = spsolve(dyn, f_vec)
        out[idx] = np.atleast_1d(np.asarray(sol, dtype=complex))
    return out


def psd_multi_input_matrix(
    H_freq: np.ndarray,
    Sx_freq: np.ndarray,
    freqs_hz: np.ndarray,
) -> dict[str, Any]:
    """Compute correlated multi-input cross-spectral response S_y(f) = H(f) S_x(f) H(f)^H and RMS."""
    h_arr = np.asarray(H_freq, dtype=complex)
    sx_arr = np.asarray(Sx_freq, dtype=complex)
    freqs = np.asarray(freqs_hz, dtype=float)
    n_f = freqs.size
    if h_arr.shape[0] != n_f or sx_arr.shape[0] != n_f:
        raise ValueError("H_freq, Sx_freq, and freqs_hz must share leading frequency dimension.")

    if h_arr.ndim == 2:
        # (n_f, n_in) single output
        sy = np.array([float(np.real(h_arr[i] @ sx_arr[i] @ np.conj(h_arr[i]))) for i in range(n_f)])
        rms = float(np.sqrt(max(0.0, float(np.trapezoid(sy, freqs)))))
        return {"output_psd": sy, "rms": rms}

    # (n_f, n_out, n_in) matrix output
    sy_mat = np.array([h_arr[i] @ sx_arr[i] @ np.conj(h_arr[i].T) for i in range(n_f)])
    diag_psd = np.real(np.diagonal(sy_mat, axis1=1, axis2=2))
    rms = np.sqrt(np.maximum(0.0, np.trapezoid(diag_psd, freqs, axis=0)))
    return {"output_psd_matrix": sy_mat, "output_psd_diag": diag_psd, "rms": rms}


class SteadyStateResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    frequencies_hz: list[float]
    magnitudes: list[float]
    phases_rad: list[float]
    resonance_frequency_hz: float
    peak_magnitude: float
    monitored_joint_id: str
    monitored_dof: int
    damping_ratio: float
    solver_version: str = FRF_SOLVER_VERSION
    units: str = "SI"
    model_hash: str
    timestamp_utc: str


class PSDResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    frequencies_hz: list[float]
    input_psd: list[float]
    output_psd: list[float]
    rms_response: float
    peak_psd_frequency_hz: float
    monitored_joint_id: str
    monitored_dof: int
    damping_ratio: float
    solver_version: str = PSD_SOLVER_VERSION
    units: str = "SI"
    model_hash: str
    timestamp_utc: str


def _prepare_frf_system(
    model: StructuralModel,
    damping_ratio: float,
    joint_id: str | None,
    dof: int,
):
    system = assemble_system(model)
    free = system.free_dofs
    if free.size == 0:
        raise ValueError("Model has no free DOFs for frequency-domain analysis.")
    K_ff = system.stiffness[free, :][:, free].tocsc()
    M_ff = system.mass[free, :][:, free].tocsc()
    m_diag = M_ff.diagonal()
    if np.all(m_diag <= 1e-12):
        raise ValueError("Model has zero mass; assign positive material density or joint masses.")
    if np.any(m_diag <= 1e-12):
        M_ff = (M_ff + sp.diags(np.where(m_diag <= 1e-12, 1e-9, 0.0), format="csc")).tocsc()

    freqs, _, _, _ = solve_modal(system, max_modes=4)
    if len(freqs) >= 2:
        w1, w2 = 2.0 * np.pi * freqs[0], 2.0 * np.pi * freqs[1]
    elif len(freqs) == 1:
        w1 = w2 = 2.0 * np.pi * freqs[0]
    else:
        w1 = w2 = 2.0 * np.pi
    alpha_m, beta_k = rayleigh_coefficients(w1, w2, damping_ratio, damping_ratio)
    C_ff = assemble_rayleigh_damping(M_ff, K_ff, alpha_m, beta_k)

    free_set = set(int(x) for x in free)
    if joint_id is not None and joint_id in system.joint_index:
        m_joint = joint_id
    else:
        m_joint = max(
            system.joint_ids,
            key=lambda jid: float(model.joints[system.joint_index[jid]].position[2]),
        )
    global_dof = system.joint_index[m_joint] * 6 + int(dof)
    if global_dof not in free_set:
        fallback_g = int(free[0])
        m_joint = system.joint_ids[fallback_g // 6]
        dof = fallback_g % 6
        col = 0
    else:
        col = int(np.where(free == global_dof)[0][0])

    return M_ff, C_ff, K_ff, m_joint, int(dof), col


def steady_state_frf(
    model: StructuralModel,
    freq_min_hz: float = 0.2,
    freq_max_hz: float = 20.0,
    n_points: int = 100,
    damping_ratio: float = 0.05,
    force_joint_id: str | None = None,
    force_dof: int = 0,
    force_amplitude: float = 1000.0,
) -> SteadyStateResult:
    if freq_min_hz < 0.0 or freq_max_hz <= freq_min_hz or n_points < 2:
        raise ValueError("Require 0 <= freq_min_hz < freq_max_hz and n_points >= 2.")
    M_ff, C_ff, K_ff, m_joint, dof, col = _prepare_frf_system(model, damping_ratio, force_joint_id, force_dof)
    freqs = np.linspace(float(freq_min_hz), float(freq_max_hz), int(n_points))
    f_amp = np.zeros(K_ff.shape[0], dtype=float)
    f_amp[col] = float(force_amplitude)
    u_freq = solve_frf_matrices(M_ff, C_ff, K_ff, f_amp, freqs)
    resp = u_freq[:, col]
    mags = np.abs(resp)
    phases = np.angle(resp)
    peak_idx = int(np.argmax(mags))
    return SteadyStateResult(
        frequencies_hz=freqs.tolist(),
        magnitudes=mags.tolist(),
        phases_rad=phases.tolist(),
        resonance_frequency_hz=float(freqs[peak_idx]),
        peak_magnitude=float(mags[peak_idx]),
        monitored_joint_id=m_joint,
        monitored_dof=dof,
        damping_ratio=float(damping_ratio),
        model_hash=compute_model_hash(model),
        timestamp_utc=utc_timestamp_now(),
    )


def psd_analysis(
    model: StructuralModel,
    freq_min_hz: float = 0.2,
    freq_max_hz: float = 20.0,
    n_points: int = 120,
    input_psd_value: float = 1.0,
    input_psd_fn: Callable[[float], float] | None = None,
    damping_ratio: float = 0.05,
    force_joint_id: str | None = None,
    force_dof: int = 0,
) -> PSDResult:
    if freq_min_hz < 0.0 or freq_max_hz <= freq_min_hz or n_points < 2:
        raise ValueError("Require 0 <= freq_min_hz < freq_max_hz and n_points >= 2.")
    M_ff, C_ff, K_ff, m_joint, dof, col = _prepare_frf_system(model, damping_ratio, force_joint_id, force_dof)
    freqs = np.linspace(float(freq_min_hz), float(freq_max_hz), int(n_points))
    f_amp = np.zeros(K_ff.shape[0], dtype=float)
    f_amp[col] = 1.0
    u_freq = solve_frf_matrices(M_ff, C_ff, K_ff, f_amp, freqs)
    h_vals = u_freq[:, col]
    if input_psd_fn is not None:
        sx = np.array([max(0.0, float(input_psd_fn(float(f)))) for f in freqs], dtype=float)
    else:
        sx = np.full(freqs.shape, max(0.0, float(input_psd_value)), dtype=float)
    sy = (np.abs(h_vals) ** 2) * sx
    rms = float(np.sqrt(max(0.0, float(np.trapezoid(sy, freqs)))))
    peak_idx = int(np.argmax(sy))
    return PSDResult(
        frequencies_hz=freqs.tolist(),
        input_psd=sx.tolist(),
        output_psd=sy.tolist(),
        rms_response=rms,
        peak_psd_frequency_hz=float(freqs[peak_idx]),
        monitored_joint_id=m_joint,
        monitored_dof=dof,
        damping_ratio=float(damping_ratio),
        model_hash=compute_model_hash(model),
        timestamp_utc=utc_timestamp_now(),
    )

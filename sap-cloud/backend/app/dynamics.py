from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy import sparse as sp
from scipy.sparse.linalg import splu

from sap_cloud_shared import StructuralModel

from .fea_kernel import (
    assemble_system,
    compute_model_hash,
    solve_modal,
    utc_timestamp_now,
)

NEWMARK_SOLVER_VERSION = "newmark-sparse-v1"
HHT_SOLVER_VERSION = "hht-alpha-opensees-v1"


def rayleigh_coefficients(
    omega1: float,
    omega2: float,
    xi1: float,
    xi2: float | None = None,
) -> tuple[float, float]:
    """Compute Rayleigh damping coefficients (alpha_m, beta_k) for C = alpha_m * M + beta_k * K."""
    if omega1 <= 0.0:
        raise ValueError("omega1 must be positive.")
    xi2_val = xi1 if xi2 is None else xi2
    if xi1 < 0.0 or xi2_val < 0.0:
        raise ValueError("Damping ratios must be non-negative.")
    if omega2 <= 0.0 or abs(omega2 - omega1) <= 1e-12 * max(omega1, omega2):
        # Single-frequency fallback: split damping equally between mass and stiffness proportional parts
        alpha_m = xi1 * omega1
        beta_k = xi1 / omega1
        return float(alpha_m), float(beta_k)
    a_mat = np.array([
        [1.0 / (2.0 * omega1), omega1 / 2.0],
        [1.0 / (2.0 * omega2), omega2 / 2.0],
    ])
    rhs = np.array([xi1, xi2_val], dtype=float)
    alpha_m, beta_k = np.linalg.solve(a_mat, rhs)
    return float(alpha_m), float(beta_k)


def assemble_rayleigh_damping(
    M_ff: sp.spmatrix | np.ndarray,
    K_ff: sp.spmatrix | np.ndarray,
    alpha_m: float,
    beta_k: float,
) -> sp.csc_matrix:
    """Return sparse Rayleigh damping matrix C_ff = alpha_m * M_ff + beta_k * K_ff."""
    m_sp = M_ff.tocsc() if sp.issparse(M_ff) else sp.csc_matrix(M_ff, dtype=float)
    k_sp = K_ff.tocsc() if sp.issparse(K_ff) else sp.csc_matrix(K_ff, dtype=float)
    return (alpha_m * m_sp + beta_k * k_sp).tocsc()


def hht_alt_to_opensees(alpha_alt: float) -> float:
    """Convert alternative HHT notation alpha_alt in [-1/3, 0] to OpenSees alpha_os in [2/3, 1]."""
    val = float(alpha_alt)
    if val < -1.0 / 3.0 - 1e-12 or val > 0.0 + 1e-12:
        raise ValueError("Alternative HHT alpha_alt must lie in [-1/3, 0].")
    return float(min(1.0, max(2.0 / 3.0, 1.0 + val)))


def hht_opensees_to_alt(alpha_os: float) -> float:
    """Convert OpenSees HHT notation alpha_os in [2/3, 1] to alternative alpha_alt in [-1/3, 0]."""
    val = float(alpha_os)
    if val < 2.0 / 3.0 - 1e-12 or val > 1.0 + 1e-12:
        raise ValueError("OpenSees HHT alpha_os must lie in [2/3, 1].")
    return float(min(0.0, max(-1.0 / 3.0, val - 1.0)))


def hht_parameters(alpha_os: float) -> tuple[float, float]:
    """Return Newmark-compatible (gamma, beta) for OpenSees HHT-alpha convention alpha_os in [2/3, 1]."""
    val = float(alpha_os)
    if val < 2.0 / 3.0 - 1e-12 or val > 1.0 + 1e-12:
        raise ValueError("OpenSees HHT alpha_os must lie in [2/3, 1].")
    gamma = (3.0 - 2.0 * val) / 2.0
    beta = ((2.0 - val) ** 2) / 4.0
    return float(gamma), float(beta)


def _validate_integration_inputs(
    M: np.ndarray | sp.spmatrix,
    C: np.ndarray | sp.spmatrix,
    K: np.ndarray | sp.spmatrix,
    F_hist: np.ndarray,
    dt: float,
    beta: float,
    gamma: float,
) -> tuple[sp.csc_matrix, sp.csc_matrix, sp.csc_matrix, np.ndarray]:
    if dt <= 0.0 or not np.isfinite(dt):
        raise ValueError("Time step dt must be finite and positive.")
    if beta <= 0.0 or not np.isfinite(beta):
        raise ValueError("Newmark beta must be finite and positive.")
    if gamma < 0.5 or not np.isfinite(gamma):
        raise ValueError("Newmark gamma must be finite and >= 0.5.")
    m_sp = M.tocsc() if sp.issparse(M) else sp.csc_matrix(np.atleast_2d(np.asarray(M, dtype=float)))
    c_sp = C.tocsc() if sp.issparse(C) else sp.csc_matrix(np.atleast_2d(np.asarray(C, dtype=float)))
    k_sp = K.tocsc() if sp.issparse(K) else sp.csc_matrix(np.atleast_2d(np.asarray(K, dtype=float)))
    n_dof = m_sp.shape[0]
    if m_sp.shape != (n_dof, n_dof) or c_sp.shape != (n_dof, n_dof) or k_sp.shape != (n_dof, n_dof):
        raise ValueError("M, C, and K must be square matrices of identical dimension.")
    f_arr = np.asarray(F_hist, dtype=float)
    if f_arr.ndim == 1:
        f_arr = f_arr[:, None]
    if f_arr.shape[0] < 2 or f_arr.shape[1] != n_dof:
        raise ValueError(f"F_hist must have shape (steps>=2, {n_dof}), got {f_arr.shape}.")
    if not np.all(np.isfinite(f_arr)):
        raise ValueError("Force history contains non-finite values.")
    return m_sp, c_sp, k_sp, f_arr


def _solve_initial_accel(
    m_sp: sp.csc_matrix,
    rhs: np.ndarray,
) -> np.ndarray:
    m_dense = m_sp.toarray()
    diag = np.diag(m_dense)
    pos = diag[diag > 1e-18]
    if pos.size == 0:
        raise ValueError("Mass matrix has no positive entries.")
    if np.allclose(m_dense, np.diag(diag), atol=1e-14):
        return rhs / np.where(diag > 1e-18, diag, 1e-9)
    return np.linalg.solve(m_dense, rhs)


def solve_newmark_matrices(
    M: np.ndarray | sp.spmatrix,
    C: np.ndarray | sp.spmatrix,
    K: np.ndarray | sp.spmatrix,
    F_hist: np.ndarray,
    dt: float,
    u0: np.ndarray | None = None,
    v0: np.ndarray | None = None,
    beta: float = 0.25,
    gamma: float = 0.50,
) -> dict[str, Any]:
    """Solve M*a + C*v + K*u = F(t) using sparse Newmark integration (default average acceleration)."""
    m_sp, c_sp, k_sp, f_arr = _validate_integration_inputs(M, C, K, F_hist, dt, beta, gamma)
    n_steps, n_dof = f_arr.shape
    u = np.zeros((n_steps, n_dof), dtype=float)
    v = np.zeros((n_steps, n_dof), dtype=float)
    a = np.zeros((n_steps, n_dof), dtype=float)
    if u0 is not None:
        u[0] = np.asarray(u0, dtype=float).reshape(n_dof)
    if v0 is not None:
        v[0] = np.asarray(v0, dtype=float).reshape(n_dof)
    a[0] = _solve_initial_accel(m_sp, f_arr[0] - c_sp @ v[0] - k_sp @ u[0])

    # Newmark constants
    c0 = 1.0 / (beta * dt * dt)
    c1 = gamma / (beta * dt)
    c2 = 1.0 / (beta * dt)
    c3 = 1.0 / (2.0 * beta) - 1.0
    c4 = gamma / beta - 1.0
    c5 = (dt / 2.0) * (gamma / beta - 2.0)
    c6 = dt * (1.0 - gamma)
    c7 = gamma * dt

    k_eff = (k_sp + c0 * m_sp + c1 * c_sp).tocsc()
    lu = splu(k_eff)

    for n in range(n_steps - 1):
        rhs = (
            f_arr[n + 1]
            + m_sp @ (c0 * u[n] + c2 * v[n] + c3 * a[n])
            + c_sp @ (c1 * u[n] + c4 * v[n] + c5 * a[n])
        )
        u[n + 1] = lu.solve(rhs)
        a[n + 1] = c0 * (u[n + 1] - u[n]) - c2 * v[n] - c3 * a[n]
        v[n + 1] = v[n] + c6 * a[n] + c7 * a[n + 1]

    times = np.arange(n_steps, dtype=float) * dt
    kinetic = np.array([0.5 * float(v[i] @ (m_sp @ v[i])) for i in range(n_steps)])
    strain = np.array([0.5 * float(u[i] @ (k_sp @ u[i])) for i in range(n_steps)])
    damping_e = np.zeros(n_steps, dtype=float)
    input_e = np.zeros(n_steps, dtype=float)
    e0 = kinetic[0] + strain[0]
    for i in range(1, n_steps):
        du = u[i] - u[i - 1]
        cv_mid = 0.5 * (c_sp @ v[i] + c_sp @ v[i - 1])
        f_mid = 0.5 * (f_arr[i] + f_arr[i - 1])
        damping_e[i] = damping_e[i - 1] + float(cv_mid @ du)
        input_e[i] = input_e[i - 1] + float(f_mid @ du)
    total_int = kinetic + strain + damping_e
    total_ext = e0 + input_e
    scale = max(float(np.max(np.abs(total_ext))), float(np.max(np.abs(total_int))), 1e-12)
    max_balance_err = float(np.max(np.abs(total_int - total_ext)) / scale)

    return {
        "times": times,
        "u": u,
        "v": v,
        "a": a,
        "kinetic_energy": kinetic,
        "strain_energy": strain,
        "damping_energy": damping_e,
        "input_energy": input_e,
        "max_relative_balance_error": max_balance_err,
    }


@dataclass
class BilinearSDOFRestoring:
    """Elastic-plastic bilinear restoring force model with trial/commit/revert state."""

    k0: float
    fy: float
    b: float = 0.02
    u_p: float = 0.0
    hysteretic_energy: float = 0.0
    _trial_u_p: float = 0.0
    _trial_f: float = 0.0
    _trial_dh: float = 0.0

    def trial(self, u_trial: float, u_prev: float, f_prev: float) -> tuple[float, float]:
        alpha = self.b
        k_hard = alpha * self.k0 / max(1.0 - alpha, 1e-12)
        f_trial = self.k0 * (u_trial - self.u_p)
        backstress = k_hard * self.u_p
        phi = abs(f_trial - backstress) - self.fy
        if phi <= 0.0:
            k_tan = self.k0
            u_p_new = self.u_p
            f_new = f_trial
            dh = 0.0
        else:
            sign = 1.0 if (f_trial - backstress) >= 0.0 else -1.0
            d_gamma = phi / (self.k0 + k_hard)
            u_p_new = self.u_p + d_gamma * sign
            f_new = self.k0 * (u_trial - u_p_new)
            k_tan = alpha * self.k0
            dh = max(0.0, 0.5 * (f_prev + f_new) * (u_p_new - self.u_p))
        self._trial_u_p = float(u_p_new)
        self._trial_f = float(f_new)
        self._trial_dh = float(dh)
        return float(f_new), float(k_tan)

    def commit(self) -> None:
        self.u_p = self._trial_u_p
        self.hysteretic_energy += self._trial_dh

    def revert(self) -> None:
        self._trial_u_p = self.u_p
        self._trial_dh = 0.0


def hht_alpha_integrate(
    M: np.ndarray | sp.spmatrix,
    C: np.ndarray | sp.spmatrix,
    K: np.ndarray | sp.spmatrix,
    F_hist: np.ndarray,
    dt: float,
    alpha_os: float = 0.9,
    u0: np.ndarray | None = None,
    v0: np.ndarray | None = None,
    nonlinear_restoring: Callable[[np.ndarray, bool], tuple[np.ndarray, np.ndarray]] | None = None,
    nonlinear_commit: Callable[[], None] | None = None,
    nonlinear_revert: Callable[[], None] | None = None,
    tol: float = 1e-8,
    max_iter: int = 30,
) -> dict[str, Any]:
    """Hilber-Hughes-Taylor alpha direct integration using OpenSees convention alpha_os in [2/3, 1].

    Equation of motion at t_{n+alpha}:
        M*a_{n+1} + alpha*(C*v_{n+1} + F_int(u_{n+1})) + (1-alpha)*(C*v_n + F_int(u_n))
            = alpha*F_ext(t_{n+1}) + (1-alpha)*F_ext(t_n)
    """
    gamma, beta = hht_parameters(alpha_os)
    m_sp, c_sp, k_sp, f_arr = _validate_integration_inputs(M, C, K, F_hist, dt, beta, gamma)
    n_steps, n_dof = f_arr.shape
    u = np.zeros((n_steps, n_dof), dtype=float)
    v = np.zeros((n_steps, n_dof), dtype=float)
    a = np.zeros((n_steps, n_dof), dtype=float)
    f_int_hist = np.zeros((n_steps, n_dof), dtype=float)
    if u0 is not None:
        u[0] = np.asarray(u0, dtype=float).reshape(n_dof)
    if v0 is not None:
        v[0] = np.asarray(v0, dtype=float).reshape(n_dof)

    if nonlinear_restoring is not None:
        f_int0, _ = nonlinear_restoring(u[0], False)
        f_int_hist[0] = f_int0
    else:
        f_int_hist[0] = k_sp @ u[0]
    a[0] = _solve_initial_accel(m_sp, f_arr[0] - c_sp @ v[0] - f_int_hist[0])

    c0 = 1.0 / (beta * dt * dt)
    c1 = gamma / (beta * dt)
    c2 = 1.0 / (beta * dt)
    c3 = 1.0 / (2.0 * beta) - 1.0
    c4 = gamma / beta - 1.0
    c5 = (dt / 2.0) * (gamma / beta - 2.0)
    c6 = dt * (1.0 - gamma)
    c7 = gamma * dt

    max_iters_used = 0
    if nonlinear_restoring is None:
        k_eff = (alpha_os * k_sp + c0 * m_sp + alpha_os * c1 * c_sp).tocsc()
        lu = splu(k_eff)
        for n in range(n_steps - 1):
            f_alpha = alpha_os * f_arr[n + 1] + (1.0 - alpha_os) * f_arr[n]
            rhs = (
                f_alpha
                - (1.0 - alpha_os) * (c_sp @ v[n] + k_sp @ u[n])
                + m_sp @ (c0 * u[n] + c2 * v[n] + c3 * a[n])
                + alpha_os * (c_sp @ (c1 * u[n] + c4 * v[n] + c5 * a[n]))
            )
            u[n + 1] = lu.solve(rhs)
            a[n + 1] = c0 * (u[n + 1] - u[n]) - c2 * v[n] - c3 * a[n]
            v[n + 1] = v[n] + c6 * a[n] + c7 * a[n + 1]
            f_int_hist[n + 1] = k_sp @ u[n + 1]
        max_iters_used = 1
    else:
        for n in range(n_steps - 1):
            f_alpha = alpha_os * f_arr[n + 1] + (1.0 - alpha_os) * f_arr[n]
            u_k = u[n].copy()
            converged = False
            f_int_k = f_int_hist[n].copy()
            for it in range(1, max_iter + 1):
                a_k = c0 * (u_k - u[n]) - c2 * v[n] - c3 * a[n]
                v_k = v[n] + c6 * a[n] + c7 * a_k
                f_int_k, k_tan = nonlinear_restoring(u_k, True)
                residual = (
                    f_alpha
                    - (m_sp @ a_k)
                    - alpha_os * (c_sp @ v_k + f_int_k)
                    - (1.0 - alpha_os) * (c_sp @ v[n] + f_int_hist[n])
                )
                r_norm = float(np.linalg.norm(residual))
                denom = max(float(np.linalg.norm(f_alpha)), float(np.linalg.norm(f_int_k)), 1.0)
                if r_norm / denom <= tol:
                    converged = True
                    max_iters_used = max(max_iters_used, it)
                    break
                k_tan_sp = k_tan if sp.issparse(k_tan) else sp.csc_matrix(np.atleast_2d(k_tan))
                k_eff = (alpha_os * k_tan_sp + c0 * m_sp + alpha_os * c1 * c_sp).tocsc()
                du = splu(k_eff).solve(residual)
                u_k = u_k + du
            if not converged:
                if nonlinear_revert is not None:
                    nonlinear_revert()
                raise RuntimeError(f"HHT-alpha Newton iteration failed to converge at step {n + 1}.")
            if nonlinear_commit is not None:
                nonlinear_commit()
            u[n + 1] = u_k
            a[n + 1] = c0 * (u_k - u[n]) - c2 * v[n] - c3 * a[n]
            v[n + 1] = v[n] + c6 * a[n] + c7 * a[n + 1]
            f_int_hist[n + 1] = f_int_k

    times = np.arange(n_steps, dtype=float) * dt
    kinetic = np.array([0.5 * float(v[i] @ (m_sp @ v[i])) for i in range(n_steps)])
    strain_plus_hyst = np.zeros(n_steps, dtype=float)
    damping_e = np.zeros(n_steps, dtype=float)
    input_e = np.zeros(n_steps, dtype=float)
    strain_plus_hyst[0] = 0.5 * float(u[0] @ f_int_hist[0])
    e0 = kinetic[0] + strain_plus_hyst[0]
    for i in range(1, n_steps):
        du = u[i] - u[i - 1]
        strain_plus_hyst[i] = strain_plus_hyst[i - 1] + 0.5 * float((f_int_hist[i] + f_int_hist[i - 1]) @ du)
        damping_e[i] = damping_e[i - 1] + 0.5 * float((c_sp @ v[i] + c_sp @ v[i - 1]) @ du)
        input_e[i] = input_e[i - 1] + 0.5 * float((f_arr[i] + f_arr[i - 1]) @ du)
    total_int = kinetic + strain_plus_hyst + damping_e
    total_ext = e0 + input_e
    scale = max(float(np.max(np.abs(total_ext))), float(np.max(np.abs(total_int))), 1e-12)
    max_balance_err = float(np.max(np.abs(total_int - total_ext)) / scale)

    return {
        "times": times,
        "u": u,
        "v": v,
        "a": a,
        "f_int": f_int_hist,
        "alpha_os": float(alpha_os),
        "alpha_alt": hht_opensees_to_alt(alpha_os),
        "gamma": gamma,
        "beta": beta,
        "max_iterations": max_iters_used,
        "kinetic_energy": kinetic,
        "internal_energy": strain_plus_hyst,
        "damping_energy": damping_e,
        "input_energy": input_e,
        "max_relative_balance_error": max_balance_err,
    }


class TimeHistoryResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    times: list[float]
    monitored_joint_id: str
    monitored_dof: int
    displacement_history: list[float]
    velocity_history: list[float]
    acceleration_history: list[float]
    base_shear_history: list[float]
    peak_displacement_m: float
    peak_acceleration_mps2: float
    peak_base_shear_n: float
    residual_displacement_m: float
    max_energy_balance_error: float
    damping_model: str
    alpha_m: float
    beta_k: float
    alpha_os: float | None = None
    alpha_alt: float | None = None
    method: str
    solver_version: str
    mass_formulation: str = "lumped"
    units: str = "SI"
    model_hash: str
    timestamp_utc: str
    energy_summary: dict[str, float] = Field(default_factory=dict)


def _prepare_model_dynamics(
    model: StructuralModel,
    damping_ratio: float,
    ground_accel: list[float] | None,
    ground_direction: Literal["X", "Y", "Z"],
    duration_s: float,
    dt: float,
    monitored_joint_id: str | None,
    monitored_dof: int | None,
):
    system = assemble_system(model)
    free = system.free_dofs
    if free.size == 0:
        raise ValueError("Model has no free DOFs for time-history analysis.")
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

    dir_idx = {"X": 0, "Y": 1, "Z": 2}[ground_direction]
    if ground_accel is not None and len(ground_accel) >= 2:
        ag = np.asarray(ground_accel, dtype=float)
    else:
        n_steps = max(2, int(round(duration_s / dt)) + 1)
        t_arr = np.arange(n_steps, dtype=float) * dt
        # Default harmonic base-acceleration pulse if caller does not supply a record
        ag = 0.1 * 9.80665 * np.sin(2.0 * np.pi * 1.5 * t_arr) * np.exp(-0.5 * t_arr)

    influence = np.zeros(system.stiffness.shape[0], dtype=float)
    for j_idx in range(len(system.joint_ids)):
        influence[j_idx * 6 + dir_idx] = 1.0
    r_free = influence[free]
    f_hist = -np.outer(ag, M_ff @ r_free)

    # Pick monitored joint (highest free node by default)
    free_set = set(int(x) for x in free)
    if monitored_joint_id is not None and monitored_joint_id in system.joint_index:
        m_joint = monitored_joint_id
    else:
        m_joint = max(
            system.joint_ids,
            key=lambda jid: float(model.joints[system.joint_index[jid]].position[2]),
        )
    dof_local = dir_idx if monitored_dof is None else int(monitored_dof)
    global_dof = system.joint_index[m_joint] * 6 + dof_local
    if global_dof not in free_set:
        # fallback to first free translational dof
        m_col = 0
        fallback_g = int(free[0])
        m_joint = system.joint_ids[fallback_g // 6]
        dof_local = fallback_g % 6
    else:
        m_col = int(np.where(free == global_dof)[0][0])

    return system, M_ff, C_ff, K_ff, f_hist, r_free, m_joint, dof_local, m_col, alpha_m, beta_k


def linear_time_history(
    model: StructuralModel,
    dt: float = 0.01,
    duration_s: float = 2.0,
    damping_ratio: float = 0.05,
    ground_accel: list[float] | None = None,
    ground_direction: Literal["X", "Y", "Z"] = "X",
    monitored_joint_id: str | None = None,
    monitored_dof: int | None = None,
    beta: float = 0.25,
    gamma: float = 0.50,
) -> TimeHistoryResult:
    """Run Newmark linear direct-integration time-history analysis on a StructuralModel."""
    _, M_ff, C_ff, K_ff, f_hist, r_free, m_joint, dof_local, m_col, alpha_m, beta_k = _prepare_model_dynamics(
        model, damping_ratio, ground_accel, ground_direction, duration_s, dt, monitored_joint_id, monitored_dof
    )
    sol = solve_newmark_matrices(M_ff, C_ff, K_ff, f_hist, dt=dt, beta=beta, gamma=gamma)
    disp_hist = sol["u"][:, m_col]
    vel_hist = sol["v"][:, m_col]
    acc_hist = sol["a"][:, m_col]
    base_shear = np.array([float(r_free @ (K_ff @ sol["u"][i] + C_ff @ sol["v"][i])) for i in range(sol["u"].shape[0])])

    return TimeHistoryResult(
        times=sol["times"].tolist(),
        monitored_joint_id=m_joint,
        monitored_dof=dof_local,
        displacement_history=disp_hist.tolist(),
        velocity_history=vel_hist.tolist(),
        acceleration_history=acc_hist.tolist(),
        base_shear_history=base_shear.tolist(),
        peak_displacement_m=float(np.max(np.abs(disp_hist))),
        peak_acceleration_mps2=float(np.max(np.abs(acc_hist))),
        peak_base_shear_n=float(np.max(np.abs(base_shear))),
        residual_displacement_m=float(disp_hist[-1]),
        max_energy_balance_error=sol["max_relative_balance_error"],
        damping_model=f"Rayleigh (xi={damping_ratio:.3f})",
        alpha_m=alpha_m,
        beta_k=beta_k,
        method="newmark_average_acceleration" if (beta == 0.25 and gamma == 0.5) else "newmark",
        solver_version=NEWMARK_SOLVER_VERSION,
        model_hash=compute_model_hash(model),
        timestamp_utc=utc_timestamp_now(),
        energy_summary={
            "peak_kinetic_j": float(np.max(sol["kinetic_energy"])),
            "peak_strain_j": float(np.max(sol["strain_energy"])),
            "final_damping_j": float(sol["damping_energy"][-1]),
            "final_input_j": float(sol["input_energy"][-1]),
        },
    )


def hht_alpha_model(
    model: StructuralModel,
    dt: float = 0.01,
    duration_s: float = 2.0,
    damping_ratio: float = 0.05,
    alpha_os: float | None = None,
    alpha_alt: float | None = None,
    ground_accel: list[float] | None = None,
    ground_direction: Literal["X", "Y", "Z"] = "X",
    monitored_joint_id: str | None = None,
    monitored_dof: int | None = None,
) -> TimeHistoryResult:
    """Run HHT-alpha time-history analysis on a StructuralModel (ADR-006 OpenSees convention)."""
    if alpha_os is not None and alpha_alt is not None:
        raise ValueError("Specify either alpha_os (OpenSees [2/3, 1]) or alpha_alt ([-1/3, 0]), not both.")
    if alpha_alt is not None:
        alpha_val = hht_alt_to_opensees(alpha_alt)
    elif alpha_os is not None:
        hht_parameters(alpha_os)
        alpha_val = float(alpha_os)
    else:
        alpha_val = 0.9

    _, M_ff, C_ff, K_ff, f_hist, r_free, m_joint, dof_local, m_col, alpha_m, beta_k = _prepare_model_dynamics(
        model, damping_ratio, ground_accel, ground_direction, duration_s, dt, monitored_joint_id, monitored_dof
    )
    sol = hht_alpha_integrate(M_ff, C_ff, K_ff, f_hist, dt=dt, alpha_os=alpha_val)
    disp_hist = sol["u"][:, m_col]
    vel_hist = sol["v"][:, m_col]
    acc_hist = sol["a"][:, m_col]
    base_shear = np.array([float(r_free @ (K_ff @ sol["u"][i] + C_ff @ sol["v"][i])) for i in range(sol["u"].shape[0])])

    return TimeHistoryResult(
        times=sol["times"].tolist(),
        monitored_joint_id=m_joint,
        monitored_dof=dof_local,
        displacement_history=disp_hist.tolist(),
        velocity_history=vel_hist.tolist(),
        acceleration_history=acc_hist.tolist(),
        base_shear_history=base_shear.tolist(),
        peak_displacement_m=float(np.max(np.abs(disp_hist))),
        peak_acceleration_mps2=float(np.max(np.abs(acc_hist))),
        peak_base_shear_n=float(np.max(np.abs(base_shear))),
        residual_displacement_m=float(disp_hist[-1]),
        max_energy_balance_error=sol["max_relative_balance_error"],
        damping_model=f"Rayleigh (xi={damping_ratio:.3f})",
        alpha_m=alpha_m,
        beta_k=beta_k,
        alpha_os=sol["alpha_os"],
        alpha_alt=sol["alpha_alt"],
        method="hht_alpha_opensees",
        solver_version=HHT_SOLVER_VERSION,
        model_hash=compute_model_hash(model),
        timestamp_utc=utc_timestamp_now(),
        energy_summary={
            "peak_kinetic_j": float(np.max(sol["kinetic_energy"])),
            "peak_internal_j": float(np.max(sol["internal_energy"])),
            "final_damping_j": float(sol["damping_energy"][-1]),
            "final_input_j": float(sol["input_energy"][-1]),
        },
    )

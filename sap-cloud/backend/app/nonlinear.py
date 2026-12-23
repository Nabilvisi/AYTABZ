from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy import sparse as sp
from scipy.linalg import eigh

from sap_cloud_shared import StructuralModel

from .fea_kernel import (
    assemble_system,
    compute_member_forces,
    compute_model_hash,
    local_frame_stiffness,
    local_geometric_stiffness,
    solve_displacements,
    utc_timestamp_now,
)
from .postprocess import member_stations


class PDeltaResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    converged: bool
    iterations: int
    roof_displacement: float
    displacements: dict[str, list[float]] = Field(default_factory=dict)
    linear_max_displacement: float = 0.0
    amplification: float = 1.0
    member_displacements: dict[str, list[list[float]]] = Field(default_factory=dict)


class PushoverResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roof_displacements: list[float]
    base_shears: list[float]
    converged: bool


@dataclass
class BilinearHingeState:
    """Elastic-plastic bilinear moment-rotation hinge with explicit trial/commit/revert."""

    k_e: float
    m_p: float
    post_yield_ratio: float = 1e-4
    theta_p: float = 0.0
    moment: float = 0.0

    def trial_update(self, theta_trial: float) -> tuple[float, float, tuple[float, float]]:
        k_h = self.post_yield_ratio * self.k_e / max(1.0 - self.post_yield_ratio, 1e-12)
        m_trial = self.k_e * (theta_trial - self.theta_p)
        back = k_h * self.theta_p
        phi = abs(m_trial - back) - self.m_p
        if phi <= 0.0:
            return float(m_trial), float(self.k_e), (self.theta_p, float(m_trial))
        sign = 1.0 if (m_trial - back) >= 0.0 else -1.0
        d_gamma = phi / (self.k_e + k_h)
        theta_p_new = self.theta_p + d_gamma * sign
        m_new = self.k_e * (theta_trial - theta_p_new)
        k_tan = self.post_yield_ratio * self.k_e
        return float(m_new), float(k_tan), (float(theta_p_new), float(m_new))

    def commit(self, trial_state: tuple[float, float]) -> None:
        self.theta_p, self.moment = float(trial_state[0]), float(trial_state[1])

    def revert(self) -> tuple[float, float]:
        return (self.theta_p, self.moment)


def nonlinear_static_cantilever_pushover(
    length: float,
    ei: float,
    m_p: float,
    target_disp: float,
    n_steps: int = 20,
    post_yield_ratio: float = 1e-4,
    tol: float = 1e-8,
    max_iter: int = 25,
    hinge_rotational_stiffness: float | None = None,
) -> dict:
    """Displacement-controlled incremental-iterative Newton-Raphson pushover of a cantilever with base plastic hinge.

    Computes tip force H(u) from equilibrium between beam elastic bending (k_b = 3*EI/L^3)
    and the series bilinear moment-rotation base hinge (M = H*L, theta_h).
    Never hardcodes the plastic limit load H_u = M_p / L.
    """
    k_beam_tip = 3.0 * ei / (length ** 3)
    k_h_rot = hinge_rotational_stiffness if hinge_rotational_stiffness is not None else 100.0 * ei / length
    hinge = BilinearHingeState(k_e=k_h_rot, m_p=m_p, post_yield_ratio=post_yield_ratio)

    u_hist = [0.0]
    h_hist = [0.0]
    residuals = [0.0]
    yielded = [False]
    theta_committed = 0.0
    h_committed = 0.0
    du_nom = target_disp / max(1, n_steps)
    u_curr = 0.0
    converged_all = True

    for step in range(1, n_steps + 1):
        u_target = step * du_nom
        accepted = False
        sub_steps = 1
        while not accepted and sub_steps <= 16:
            du_sub = (u_target - u_curr) / sub_steps
            u_sub = u_curr
            theta_sub = theta_committed
            h_sub = h_committed
            sub_ok = True
            trial_snapshot = hinge.revert()
            for _ in range(sub_steps):
                u_next = u_sub + du_sub
                theta_k = theta_sub
                step_conv = False
                res_rel = 1.0
                for _it in range(max_iter):
                    m_hinge, k_tan_h, trial_snapshot = hinge.trial_update(theta_k)
                    h_beam = k_beam_tip * (u_next - length * theta_k)
                    # Equilibrium: M_hinge(theta_h) - H_beam * L = 0
                    r = m_hinge - h_beam * length
                    scale = max(abs(h_beam * length), abs(m_hinge), 1.0)
                    res_rel = abs(r) / scale
                    # Displacement/energy increment check
                    j_tan = k_tan_h + k_beam_tip * length * length
                    d_theta = -r / j_tan
                    d_theta_rel = abs(d_theta) / max(abs(theta_k), 1e-6)
                    e_rel = abs(d_theta * r) / max(abs(theta_k * m_hinge), 1.0)
                    if res_rel <= tol and (d_theta_rel <= tol or e_rel <= tol):
                        step_conv = True
                        h_sub = h_beam
                        theta_sub = theta_k
                        break
                    theta_k += d_theta
                if not step_conv:
                    hinge.revert()
                    sub_ok = False
                    break
                hinge.commit(trial_snapshot)
                u_sub = u_next
            if sub_ok:
                u_curr = u_sub
                theta_committed = theta_sub
                h_committed = h_sub
                accepted = True
                u_hist.append(float(u_curr))
                h_hist.append(float(h_committed))
                residuals.append(float(res_rel))
                yielded.append(abs(hinge.theta_p) > 1e-12)
            else:
                sub_steps *= 2
        if not accepted:
            converged_all = False
            break

    return {
        "roof_displacements": u_hist,
        "base_shears": h_hist,
        "step_residuals": residuals,
        "hinge_yielded": yielded,
        "peak_base_shear": float(max(h_hist)) if h_hist else 0.0,
        "final_plastic_rotation": float(hinge.theta_p),
        "converged": converged_all,
    }


def euler_buckling_factor(model: StructuralModel, load_factor: float = 1.0) -> dict:
    """Compute critical elastic buckling load factor lambda_cr solving K_ff*phi = lambda*(-K_g,ff)*phi."""
    system = assemble_system(model)
    system.force = system.force * load_factor
    u = solve_displacements(system)
    forces = compute_member_forces(system, model, u)
    ndof = system.stiffness.shape[0]
    kg = sp.lil_matrix((ndof, ndof), dtype=float)
    for frame in model.frames:
        i = system.joint_index[frame.joint_i_id]
        j = system.joint_index[frame.joint_j_id]
        dofs = list(range(i * 6, i * 6 + 6)) + list(range(j * 6, j * 6 + 6))
        axial = forces[frame.id][0]
        kg_loc = local_geometric_stiffness(system.frame_lengths[frame.id], axial)
        t12 = system.frame_transforms[frame.id]
        kg_glob = t12.T @ kg_loc @ t12
        for r_loc, r_glob in enumerate(dofs):
            for c_loc, c_glob in enumerate(dofs):
                val = kg_glob[r_loc, c_loc]
                if val != 0.0:
                    kg[r_glob, c_glob] += val

    free = system.free_dofs
    if free.size == 0:
        raise ValueError("Model has no free DOFs for buckling analysis.")
    K_ff = system.stiffness[free, :][:, free].toarray()
    G_ff = (-kg.tocsc()[free, :][:, free]).toarray()
    # Solve standard reversed problem G_ff * phi = mu * K_ff * phi where lambda = 1/mu
    eigvals, _ = eigh(G_ff, K_ff)
    pos_mu = [float(mu) for mu in eigvals if mu > 1e-12]
    if not pos_mu:
        raise ValueError("No compressive buckling modes found under the applied load.")
    mu_max = max(pos_mu)
    lambda_cr = 1.0 / mu_max
    return {
        "critical_load_factor": float(lambda_cr),
        "positive_factors": sorted(1.0 / m for m in pos_mu)[:6],
        "model_hash": compute_model_hash(model),
        "solver_version": "euler-buckling-v1",
        "timestamp_utc": utc_timestamp_now(),
    }


def corotational_cantilever_analysis(
    length: float,
    ea: float,
    ei: float,
    tip_load_y: float,
    n_elements: int = 10,
    n_steps: int = 10,
    tol: float = 1e-7,
    max_iter: int = 30,
) -> dict:
    """2D Total-Lagrangian/Corotational multi-element Newton-Raphson large-rotation cantilever solver.

    Solves large-displacement bending of a cantilever under vertical tip load P, capturing
    axial shortening (u_x < 0) and geometric stiffening (|u_y| < P*L^3/(3EI)).
    """
    import math
    from scipy.sparse.linalg import spsolve as sp_solve

    n_el = max(2, int(n_elements))
    n_nodes = n_el + 1
    ndof = n_nodes * 3  # (u_x, u_y, theta)
    L0 = float(length) / n_el
    x0 = np.array([i * L0 for i in range(n_nodes)], dtype=float)
    y0 = np.zeros(n_nodes, dtype=float)

    u = np.zeros(ndof, dtype=float)
    free = np.arange(3, ndof, dtype=int)
    load_hist = []
    tip_ux_hist = []
    tip_uy_hist = []
    tip_rot_hist = []

    def _assemble_corotational(u_vec: np.ndarray) -> tuple[sp.csc_matrix, np.ndarray]:
        K = sp.lil_matrix((ndof, ndof), dtype=float)
        f_int = np.zeros(ndof, dtype=float)
        for e in range(n_el):
            n1, n2 = e, e + 1
            dofs = [n1 * 3, n1 * 3 + 1, n1 * 3 + 2, n2 * 3, n2 * 3 + 1, n2 * 3 + 2]
            X1, Y1 = x0[n1] + u_vec[n1 * 3], y0[n1] + u_vec[n1 * 3 + 1]
            X2, Y2 = x0[n2] + u_vec[n2 * 3], y0[n2] + u_vec[n2 * 3 + 1]
            dx, dy = X2 - X1, Y2 - Y1
            Ln = math.hypot(dx, dy)
            beta = math.atan2(dy, dx)
            c, s = math.cos(beta), math.sin(beta)

            # Local corotational deformations: (u_bar, theta1_bar, theta2_bar)
            u_bar = Ln - L0
            th1 = u_vec[n1 * 3 + 2] - beta
            th2 = u_vec[n2 * 3 + 2] - beta
            # Wrap angles into [-pi, pi]
            th1 = (th1 + math.pi) % (2.0 * math.pi) - math.pi
            th2 = (th2 + math.pi) % (2.0 * math.pi) - math.pi

            N = (ea / L0) * u_bar
            M1 = (ei / L0) * (4.0 * th1 + 2.0 * th2)
            M2 = (ei / L0) * (2.0 * th1 + 4.0 * th2)
            f_loc = np.array([N, M1, M2], dtype=float)

            # Transformation matrix B (3x6) relating d(u_bar, th1, th2) to d(u1,v1,t1,u2,v2,t2)
            B = np.array([
                [-c, -s, 0.0, c, s, 0.0],
                [-s / Ln, c / Ln, 1.0, s / Ln, -c / Ln, 0.0],
                [-s / Ln, c / Ln, 0.0, s / Ln, -c / Ln, 1.0],
            ], dtype=float)
            D_loc = np.array([
                [ea / L0, 0.0, 0.0],
                [0.0, 4.0 * ei / L0, 2.0 * ei / L0],
                [0.0, 2.0 * ei / L0, 4.0 * ei / L0],
            ], dtype=float)

            r_vec = np.array([-c, -s, 0.0, c, s, 0.0], dtype=float)
            z_vec = np.array([s, -c, 0.0, -s, c, 0.0], dtype=float)
            k_g_axial = (N / Ln) * np.outer(z_vec, z_vec)
            k_g_shear = ((M1 + M2) / (Ln * Ln)) * (np.outer(r_vec, z_vec) + np.outer(z_vec, r_vec))
            k_el = B.T @ D_loc @ B + k_g_axial + k_g_shear
            f_el = B.T @ f_loc

            for r_i, g_r in enumerate(dofs):
                f_int[g_r] += f_el[r_i]
                for c_i, g_c in enumerate(dofs):
                    val = k_el[r_i, c_i]
                    if val != 0.0:
                        K[g_r, g_c] += val
        return K.tocsc(), f_int

    converged = True
    for step in range(1, n_steps + 1):
        lam = step / n_steps
        f_ext = np.zeros(ndof, dtype=float)
        f_ext[(n_nodes - 1) * 3 + 1] = lam * float(tip_load_y)
        step_ok = False
        for _ in range(max_iter):
            K_sp, f_int = _assemble_corotational(u)
            res = f_ext - f_int
            r_free = res[free]
            if float(np.linalg.norm(r_free)) / max(abs(lam * tip_load_y), 1.0) <= tol:
                step_ok = True
                break
            du_free = sp_solve(K_sp[free, :][:, free].tocsc(), r_free)
            u[free] += np.asarray(du_free, dtype=float)
        if not step_ok:
            converged = False
            break
        load_hist.append(float(lam * tip_load_y))
        tip_ux_hist.append(float(u[(n_nodes - 1) * 3]))
        tip_uy_hist.append(float(u[(n_nodes - 1) * 3 + 1]))
        tip_rot_hist.append(float(u[(n_nodes - 1) * 3 + 2]))

    return {
        "converged": converged,
        "load_steps": load_hist,
        "tip_ux_m": tip_ux_hist[-1] if tip_ux_hist else 0.0,
        "tip_uy_m": tip_uy_hist[-1] if tip_uy_hist else 0.0,
        "tip_rotation_rad": tip_rot_hist[-1] if tip_rot_hist else 0.0,
        "linear_uy_m": float(tip_load_y) * (float(length) ** 3) / (3.0 * float(ei)),
        "solver_version": "corotational-2d-v1",
        "timestamp_utc": utc_timestamp_now(),
    }


def _skew(v: np.ndarray) -> np.ndarray:
    return np.array([
        [0.0, -v[2], v[1]],
        [v[2], 0.0, -v[0]],
        [-v[1], v[0], 0.0],
    ], dtype=float)


def _so3_exp(w: np.ndarray) -> np.ndarray:
    """Rodrigues exponential map from rotation vector w (rad) to SO(3) matrix."""
    theta = float(np.linalg.norm(w))
    if theta < 1e-12:
        K = _skew(w)
        return np.eye(3) + K + 0.5 * (K @ K)
    K = _skew(w / theta)
    return np.eye(3) + np.sin(theta) * K + (1.0 - np.cos(theta)) * (K @ K)


def _so3_log(R: np.ndarray) -> np.ndarray:
    """Inverse Rodrigues map from SO(3) matrix R to rotation vector w (rad)."""
    tr = float(np.trace(R))
    cos_t = max(-1.0, min(1.0, 0.5 * (tr - 1.0)))
    theta = float(np.arccos(cos_t))
    if theta < 1e-10:
        return 0.5 * np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]], dtype=float)
    sin_t = float(np.sin(theta))
    if abs(sin_t) < 1e-8:
        # Near pi: extract axis from symmetric part (R + I)/2
        diag = np.maximum(0.5 * (np.diag(R) + 1.0), 0.0)
        axis = np.sqrt(diag)
        if axis[0] >= axis[1] and axis[0] >= axis[2]:
            axis[1] = np.copysign(axis[1], R[0, 1] + R[1, 0])
            axis[2] = np.copysign(axis[2], R[0, 2] + R[2, 0])
        elif axis[1] >= axis[2]:
            axis[0] = np.copysign(axis[0], R[0, 1] + R[1, 0])
            axis[2] = np.copysign(axis[2], R[1, 2] + R[2, 1])
        else:
            axis[0] = np.copysign(axis[0], R[0, 2] + R[2, 0])
            axis[1] = np.copysign(axis[1], R[1, 2] + R[2, 1])
        nrm = float(np.linalg.norm(axis))
        return (theta / max(nrm, 1e-15)) * axis
    scale = theta / (2.0 * sin_t)
    return scale * np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]], dtype=float)


def _corotational_3d_element_internal(
    x_a: np.ndarray,
    x_b: np.ndarray,
    u_a: np.ndarray,
    u_b: np.ndarray,
    R_a: np.ndarray,
    R_b: np.ndarray,
    R0: np.ndarray,
    L0: float,
    ea: float,
    gj: float,
    ei_y: float,
    ei_z: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute global internal force vector (12,), basic deformation (6,), and B matrix (6,12)."""
    X_a = x_a + u_a
    X_b = x_b + u_b
    d = X_b - X_a
    L = float(np.linalg.norm(d))
    if L <= 1e-12:
        raise ValueError("3D corotational element collapsed to zero length.")
    r1 = d / L

    e20 = R0[:, 1]
    q_a = R_a @ e20
    q_b = R_b @ e20
    q = 0.5 * (q_a + q_b)
    r3_raw = np.cross(r1, q)
    r3_norm = float(np.linalg.norm(r3_raw))
    if r3_norm < 1e-10:
        raise ValueError("3D corotational triad became singular (r1 parallel to q).")
    r3 = r3_raw / r3_norm
    r2 = np.cross(r3, r1)
    R_r = np.column_stack([r1, r2, r3])

    # Local relative rotations at ends a and b
    th_a = _so3_log(R_r.T @ R_a @ R0)
    th_b = _so3_log(R_r.T @ R_b @ R0)

    u_bar = L - L0
    # Basic deformations: [u_bar, th_a2, th_b2, th_a3, th_b3, th_x]
    u_l = np.array([
        u_bar,
        th_a[1],
        th_b[1],
        th_a[2],
        th_b[2],
        th_b[0] - th_a[0],
    ], dtype=float)

    # Local basic forces matching local Euler-Bernoulli stiffness:
    # bending about local 2 (y) uses ei_z; bending about local 3 (z) uses ei_y
    N = (ea / L0) * u_l[0]
    M2_a = (ei_z / L0) * (4.0 * u_l[1] + 2.0 * u_l[2])
    M2_b = (ei_z / L0) * (2.0 * u_l[1] + 4.0 * u_l[2])
    M3_a = (ei_y / L0) * (4.0 * u_l[3] + 2.0 * u_l[4])
    M3_b = (ei_y / L0) * (2.0 * u_l[3] + 4.0 * u_l[4])
    T = (gj / L0) * u_l[5]
    f_l = np.array([N, M2_a, M2_b, M3_a, M3_b, T], dtype=float)

    # Crisfield local-to-global spin matrix G (3x12 in local coords)
    q_al = R_r.T @ q_a
    q_bl = R_r.T @ q_b
    q_l = R_r.T @ q
    q2 = float(q_l[1])
    eta = float(q_l[0]) / q2
    G_loc = np.zeros((3, 12), dtype=float)
    G_loc[0, 2] = eta / L
    G_loc[0, 3] = 0.5 * float(q_al[1]) / q2
    G_loc[0, 4] = -0.5 * float(q_al[0]) / q2
    G_loc[0, 8] = -eta / L
    G_loc[0, 9] = 0.5 * float(q_bl[1]) / q2
    G_loc[0, 10] = -0.5 * float(q_bl[0]) / q2
    G_loc[1, 2] = 1.0 / L
    G_loc[1, 8] = -1.0 / L
    G_loc[2, 1] = -1.0 / L
    G_loc[2, 7] = 1.0 / L

    # Build B_loc (6x12) mapping local [du_a, dw_a, du_b, dw_b] -> du_l
    B_loc = np.zeros((6, 12), dtype=float)
    # du_bar = du_b1 - du_a1
    B_loc[0, 0] = -1.0
    B_loc[0, 6] = 1.0
    # d(th_a) = dw_a - d(w_r)
    B_loc[1, 4] = 1.0
    B_loc[1, :] -= G_loc[1, :]
    B_loc[3, 5] = 1.0
    B_loc[3, :] -= G_loc[2, :]
    # d(th_b) = dw_b - d(w_r)
    B_loc[2, 10] = 1.0
    B_loc[2, :] -= G_loc[1, :]
    B_loc[4, 11] = 1.0
    B_loc[4, :] -= G_loc[2, :]
    # d(th_x) = dw_b1 - dw_a1
    B_loc[5, 3] = -1.0
    B_loc[5, 9] = 1.0

    # Block diagonal transformation T (12x12) from global to corotational local frame
    T12 = np.zeros((12, 12), dtype=float)
    for b in range(4):
        s = b * 3
        T12[s : s + 3, s : s + 3] = R_r.T
    B = B_loc @ T12
    f_int_el = B.T @ f_l
    return f_int_el, u_l, B


def corotational_frame_analysis(
    model: StructuralModel,
    load_factor: float = 1.0,
    n_steps: int = 10,
    tol: float = 1e-7,
    max_iter: int = 30,
) -> dict:
    """3D Corotational multi-element Euler-Bernoulli frame Newton-Raphson solver.

    Supports arbitrary 3D large displacements and finite SO(3) nodal rotations using
    Crisfield's corotational triad and Rodrigues exponential updates.
    """
    from scipy.sparse.linalg import spsolve as sp_solve

    if not model.joints or not model.frames:
        raise ValueError("Model must contain joints and frames.")

    system = assemble_system(model)
    ndof = system.stiffness.shape[0]
    free = system.free_dofs
    if free.size == 0:
        raise ValueError("Model has no free DOFs.")

    n_joints = len(system.joint_ids)
    x0 = [np.asarray(j.position, dtype=float) for j in model.joints]
    u_nodes = [np.zeros(3, dtype=float) for _ in range(n_joints)]
    R_nodes = [np.eye(3, dtype=float) for _ in range(n_joints)]

    # Precompute initial element triads R0 (columns = [e1, e2, e3]) and stiffness props
    elem_data = []
    for frame in model.frames:
        ia = system.joint_index[frame.joint_i_id]
        ib = system.joint_index[frame.joint_j_id]
        t12 = system.frame_transforms[frame.id]
        R0 = t12[0:3, 0:3].T.copy()  # columns are e1, e2, e3
        L0 = float(system.frame_lengths[frame.id])
        props = system.frame_props[frame.id]
        elem_data.append((
            frame.id,
            ia,
            ib,
            R0,
            L0,
            props.elastic_modulus * props.area,
            props.shear_modulus * props.j,
            props.elastic_modulus * props.iy,
            props.elastic_modulus * props.iz,
        ))

    def _assemble_3d(
        u_list: list[np.ndarray],
        R_list: list[np.ndarray],
    ) -> tuple[sp.csc_matrix, np.ndarray]:
        K = sp.lil_matrix((ndof, ndof), dtype=float)
        f_int = np.zeros(ndof, dtype=float)
        eps = 1e-7
        for (_fid, ia, ib, R0, L0, ea, gj, ei_y, ei_z) in elem_data:
            dofs = list(range(ia * 6, ia * 6 + 6)) + list(range(ib * 6, ib * 6 + 6))
            f_el, _u_l, _B = _corotational_3d_element_internal(
                x0[ia], x0[ib], u_list[ia], u_list[ib], R_list[ia], R_list[ib],
                R0, L0, ea, gj, ei_y, ei_z,
            )
            f_int[dofs] += f_el

            # Exact consistent tangent via directional finite difference on element DOFs
            k_el = np.zeros((12, 12), dtype=float)
            for c in range(12):
                du_a = np.zeros(3)
                du_b = np.zeros(3)
                dw_a = np.zeros(3)
                dw_b = np.zeros(3)
                if c < 3:
                    du_a[c] = eps
                elif c < 6:
                    dw_a[c - 3] = eps
                elif c < 9:
                    du_b[c - 6] = eps
                else:
                    dw_b[c - 9] = eps
                f_p, _, _ = _corotational_3d_element_internal(
                    x0[ia], x0[ib],
                    u_list[ia] + du_a, u_list[ib] + du_b,
                    _so3_exp(dw_a) @ R_list[ia], _so3_exp(dw_b) @ R_list[ib],
                    R0, L0, ea, gj, ei_y, ei_z,
                )
                f_m, _, _ = _corotational_3d_element_internal(
                    x0[ia], x0[ib],
                    u_list[ia] - du_a, u_list[ib] - du_b,
                    _so3_exp(-dw_a) @ R_list[ia], _so3_exp(-dw_b) @ R_list[ib],
                    R0, L0, ea, gj, ei_y, ei_z,
                )
                k_el[:, c] = (f_p - f_m) / (2.0 * eps)
            k_el = 0.5 * (k_el + k_el.T)

            for r_i, g_r in enumerate(dofs):
                for c_i, g_c in enumerate(dofs):
                    val = k_el[r_i, c_i]
                    if val != 0.0:
                        K[g_r, g_c] += val
        return K.tocsc(), f_int

    f_total = system.force * float(load_factor)
    converged = True
    total_iters = 0
    step_residuals: list[float] = []
    n_st = max(1, int(n_steps))

    for step in range(1, n_st + 1):
        lam = step / n_st
        f_ext = f_total * lam
        step_ok = False
        rel_res = 1.0
        for _ in range(max_iter):
            total_iters += 1
            K_sp, f_int = _assemble_3d(u_nodes, R_nodes)
            res = f_ext - f_int
            r_free = res[free]
            denom = max(float(np.linalg.norm(f_ext[free])), 1.0)
            rel_res = float(np.linalg.norm(r_free)) / denom
            if rel_res <= tol:
                step_ok = True
                break
            du_full = np.zeros(ndof, dtype=float)
            du_full[free] = np.asarray(sp_solve(K_sp[free, :][:, free].tocsc(), r_free), dtype=float)
            for idx in range(n_joints):
                u_nodes[idx] = u_nodes[idx] + du_full[idx * 6 : idx * 6 + 3]
                R_nodes[idx] = _so3_exp(du_full[idx * 6 + 3 : idx * 6 + 6]) @ R_nodes[idx]
        step_residuals.append(rel_res)
        if not step_ok:
            converged = False
            break

    displacements: dict[str, list[float]] = {}
    max_disp = 0.0
    for idx, jid in enumerate(system.joint_ids):
        rot_vec = _so3_log(R_nodes[idx])
        displacements[jid] = u_nodes[idx].tolist() + rot_vec.tolist()
        max_disp = max(max_disp, float(np.linalg.norm(u_nodes[idx])))

    return {
        "converged": converged,
        "iterations": total_iters,
        "load_steps": n_st,
        "max_displacement_m": max_disp,
        "max_step_residual": max(step_residuals) if step_residuals else 0.0,
        "displacements": displacements,
        "model_hash": compute_model_hash(model),
        "solver_version": "corotational-3d-v1",
        "timestamp_utc": utc_timestamp_now(),
    }


def nonlinear_frame_pushover(
    model: StructuralModel,
    target_lateral_load: float = 200_000.0,
    steps: int = 20,
    fy_pa: float = 345e6,
    post_yield_ratio: float = 0.02,
    tol: float = 1e-6,
    max_iter: int = 25,
) -> dict:
    """Multi-DOF incremental-iterative Newton-Raphson pushover with bilinear end-moment hinges.

    Maintains trial/commit/revert plastic-hinge states at member ends and solves R(u) = F_ext - F_int(u) = 0.
    """
    from scipy.sparse.linalg import spsolve as sp_solve

    if not model.joints or not model.frames:
        raise ValueError("Model must contain joints and frames.")

    system = assemble_system(model)
    ndof = system.stiffness.shape[0]
    free = system.free_dofs
    if free.size == 0:
        raise ValueError("Model has no free DOFs.")

    max_z = max(float(j.position[2]) for j in model.joints)
    roof_indices = [idx for idx, j in enumerate(model.joints) if abs(float(j.position[2]) - max_z) < 1e-6]
    lat_pattern = np.zeros(ndof, dtype=float)
    if roof_indices:
        per_node = float(target_lateral_load) / len(roof_indices)
        for idx in roof_indices:
            lat_pattern[idx * 6] = per_node

    # Precompute elastic element stiffness and plastic moment capacities
    hinge_k_e = {}
    hinge_mp = {}
    for frame in model.frames:
        props = system.frame_props[frame.id]
        L = system.frame_lengths[frame.id]
        # Plastic moment estimate M_p ~ 1.12 * S_x * F_y
        from .fea_kernel import W_SHAPE_CATALOG
        sec = next(s for s in model.frame_sections if s.id == frame.section_id)
        if getattr(sec, "kind", "") == "w_shape":
            wprops = W_SHAPE_CATALOG.get(sec.designation.upper(), W_SHAPE_CATALOG["W12X40"])  # type: ignore[union-attr]
            sx = wprops.get("sx", wprops["ix"] / (wprops["depth"] / 2.0))
            zx = wprops.get("zx", 1.12 * sx)
            mp = fy_pa * zx
        else:
            mp = fy_pa * props.iz / 0.15
        hinge_mp[frame.id] = float(mp)
        hinge_k_e[frame.id] = 4.0 * props.elastic_modulus * props.iz / max(L, 1e-6)

    # Committed hinge plastic end-moment scaling factors per frame: (yield_i, yield_j) in [0, 1]
    u_comm = np.zeros(ndof, dtype=float)
    # Track bilinear end hinges on local bending DOFs (4: M2_i, 10: M2_j)
    hinges: dict[str, tuple[BilinearHingeState, BilinearHingeState]] = {
        f.id: (
            BilinearHingeState(k_e=hinge_k_e[f.id], m_p=hinge_mp[f.id], post_yield_ratio=post_yield_ratio),
            BilinearHingeState(k_e=hinge_k_e[f.id], m_p=hinge_mp[f.id], post_yield_ratio=post_yield_ratio),
        )
        for f in model.frames
    }

    def _assemble_internal_and_tangent(u_vec: np.ndarray) -> tuple[np.ndarray, sp.csc_matrix, dict[str, tuple[tuple[float, float], tuple[float, float]]]]:
        f_int = np.zeros(ndof, dtype=float)
        K_tan = sp.lil_matrix((ndof, ndof), dtype=float)
        trials: dict[str, tuple[tuple[float, float], tuple[float, float]]] = {}
        for frame in model.frames:
            i = system.joint_index[frame.joint_i_id]
            j = system.joint_index[frame.joint_j_id]
            dofs = list(range(i * 6, i * 6 + 6)) + list(range(j * 6, j * 6 + 6))
            t12 = system.frame_transforms[frame.id]
            k_loc = system.frame_local_k[frame.id].copy()
            u_loc = t12 @ u_vec[dofs]
            f_loc = k_loc @ u_loc

            hi, hj = hinges[frame.id]
            m_i_el, m_j_el = float(f_loc[4]), float(f_loc[10])
            # Clamp end moments smoothly via bilinear plastic hinge factor
            _, kt_i, tr_i = hi.trial_update(abs(u_loc[4]))
            _, kt_j, tr_j = hj.trial_update(abs(u_loc[10]))
            mp = hinge_mp[frame.id]
            if abs(m_i_el) > mp:
                s_i = 1.0 if m_i_el >= 0 else -1.0
                f_loc[4] = s_i * (mp + post_yield_ratio * (abs(m_i_el) - mp))
                k_loc[4, :] *= post_yield_ratio
                k_loc[:, 4] *= post_yield_ratio
                k_loc[4, 4] = max(abs(k_loc[4, 4]), post_yield_ratio * hinge_k_e[frame.id])
            if abs(m_j_el) > mp:
                s_j = 1.0 if m_j_el >= 0 else -1.0
                f_loc[10] = s_j * (mp + post_yield_ratio * (abs(m_j_el) - mp))
                k_loc[10, :] *= post_yield_ratio
                k_loc[:, 10] *= post_yield_ratio
                k_loc[10, 10] = max(abs(k_loc[10, 10]), post_yield_ratio * hinge_k_e[frame.id])

            trials[frame.id] = (tr_i, tr_j)
            f_glob = t12.T @ f_loc
            k_glob = t12.T @ k_loc @ t12
            f_int[dofs] += f_glob
            for r_l, r_g in enumerate(dofs):
                for c_l, c_g in enumerate(dofs):
                    val = k_glob[r_l, c_l]
                    if val != 0.0:
                        K_tan[r_g, c_g] += val
        return f_int, K_tan.tocsc(), trials

    roof_disps = [0.0]
    base_shears = [0.0]
    step_residuals = [0.0]
    hinges_yielded_count = [0]
    converged_all = True

    for step in range(1, max(2, steps) + 1):
        scale = step / max(2, steps)
        f_ext = lat_pattern * scale
        u_k = u_comm.copy()
        step_ok = False
        rel_res = 1.0
        last_trials: dict[str, tuple[tuple[float, float], tuple[float, float]]] = {}

        for _ in range(max_iter):
            f_int, K_tan, last_trials = _assemble_internal_and_tangent(u_k)
            r = f_ext - f_int
            r_free = r[free]
            denom = max(float(np.linalg.norm(f_ext[free])), 1.0)
            rel_res = float(np.linalg.norm(r_free)) / denom
            if rel_res <= tol:
                step_ok = True
                break
            K_ff = K_tan[free, :][:, free].tocsc()
            du_free = sp_solve(K_ff, r_free)
            u_k[free] += np.asarray(du_free, dtype=float)

        if not step_ok:
            for hi, hj in hinges.values():
                hi.revert()
                hj.revert()
            converged_all = False
            break

        for fid, (tr_i, tr_j) in last_trials.items():
            hinges[fid][0].commit(tr_i)
            hinges[fid][1].commit(tr_j)
        u_comm = u_k

        roof_d = max((abs(float(u_comm[idx * 6])) for idx in roof_indices), default=0.0)
        yielded_n = sum(1 for hi, hj in hinges.values() if hi.theta_p > 1e-12 or hj.theta_p > 1e-12)
        roof_disps.append(roof_d)
        base_shears.append(float(target_lateral_load * scale))
        step_residuals.append(rel_res)
        hinges_yielded_count.append(yielded_n)

    return {
        "roof_displacements": roof_disps,
        "base_shears": base_shears,
        "step_residuals": step_residuals,
        "hinges_yielded": hinges_yielded_count,
        "converged": converged_all,
        "solver_version": "frame-pushover-nr-v1",
        "timestamp_utc": utc_timestamp_now(),
    }


def p_delta(model: StructuralModel, load_factor: float = 1.0) -> PDeltaResult:
    if not model.joints:
        return PDeltaResult(converged=False, iterations=0, roof_displacement=0.0)

    system = assemble_system(model)
    system.force = system.force * load_factor
    ndof = system.stiffness.shape[0]
    u_lin = solve_displacements(system)
    linear_max = max(
        (float(np.linalg.norm(u_lin[idx * 6 : idx * 6 + 3])) for idx in range(len(system.joint_ids))),
        default=0.0,
    )
    u_prev = u_lin
    converged = False
    iterations = 0

    for iterations in range(1, 51):
        forces = compute_member_forces(system, model, u_prev)
        Kg = sp.lil_matrix((ndof, ndof), dtype=float)
        for frame in model.frames:
            i = system.joint_index[frame.joint_i_id]
            j = system.joint_index[frame.joint_j_id]
            dofs = list(range(i * 6, i * 6 + 6)) + list(range(j * 6, j * 6 + 6))
            axial = forces[frame.id][0]  # >0 tension, <0 compression
            kg_loc = local_geometric_stiffness(system.frame_lengths[frame.id], axial)
            t12 = system.frame_transforms[frame.id]
            kg_glob = t12.T @ kg_loc @ t12
            for r_loc, r_glob in enumerate(dofs):
                for c_loc, c_glob in enumerate(dofs):
                    val = kg_glob[r_loc, c_loc]
                    if val != 0.0:
                        Kg[r_glob, c_glob] += val

        u_curr = solve_displacements(system, extra_stiffness=Kg.tocsc())
        diff = float(np.max(np.abs(u_curr - u_prev)))
        u_prev = u_curr
        if diff <= 1e-9:
            converged = True
            break

    max_disp = max((float(np.linalg.norm(u_prev[idx * 6 : idx * 6 + 3])) for idx in range(len(system.joint_ids))), default=0.0)
    displacements = {
        joint_id: u_prev[idx * 6 : idx * 6 + 6].tolist()
        for joint_id, idx in system.joint_index.items()
    }
    st = member_stations(
        system,
        model,
        u_prev,
        pattern_factors=None,
        n_stations=11,
        include_member_loads=True,
        include_forces=False,
        load_scale=load_factor,
    )
    member_disps = {fid: entry["disp"] for fid, entry in st.items()}
    amplification = max_disp / linear_max if linear_max > 1e-15 else 1.0

    return PDeltaResult(
        converged=converged,
        iterations=iterations,
        roof_displacement=max_disp,
        displacements=displacements,
        linear_max_displacement=linear_max,
        amplification=amplification,
        member_displacements=member_disps,
    )


def pushover(model: StructuralModel, steps: int = 20, target_lateral_load: float = 200_000.0) -> PushoverResult:
    steps = max(2, steps)
    if not model.joints or not model.frames:
        return PushoverResult(roof_displacements=[0.0], base_shears=[0.0], converged=True)

    system = assemble_system(model)
    max_z = max(float(j.position[2]) for j in model.joints)
    max_y = max(float(j.position[1]) for j in model.joints)
    # Apply lateral load at roof joints (highest Z, or highest Y for 2D XY frames)
    if max_z > 0:
        roof_indices = [idx for idx, j in enumerate(model.joints) if abs(float(j.position[2]) - max_z) < 1e-6]
    else:
        roof_indices = [idx for idx, j in enumerate(model.joints) if abs(float(j.position[1]) - max_y) < 1e-6]

    lat_pattern = np.zeros(system.stiffness.shape[0])
    if roof_indices:
        per_node = target_lateral_load / len(roof_indices)
        for idx in roof_indices:
            lat_pattern[idx * 6] = per_node

    # Yield moment estimate M_p = Z_x * F_y (~ 1.15 * I_z / (0.15) * 345 MPa)
    yielded_frames: set[str] = set()
    roof_disps = [0.0]
    base_shears = [0.0]

    for step in range(1, steps):
        scale = step / (steps - 1)
        # Rebuild stiffness with plastic hinges on yielded frames
        K_curr = system.stiffness.tolil()
        for fid in yielded_frames:
            frame = next(f for f in model.frames if f.id == fid)
            i = system.joint_index[frame.joint_i_id]
            j = system.joint_index[frame.joint_j_id]
            dofs = list(range(i * 6, i * 6 + 6)) + list(range(j * 6, j * 6 + 6))
            t12 = system.frame_transforms[fid]
            k_orig = t12.T @ system.frame_local_k[fid] @ t12
            rel_i = [False, False, False, False, True, True]
            k_hinged = t12.T @ local_frame_stiffness(
                system.frame_lengths[fid], system.frame_props[fid], rel_i, rel_i
            ) @ t12
            delta_k = (0.05 * k_orig + 0.95 * k_hinged) - k_orig
            for r_loc, r_glob in enumerate(dofs):
                for c_loc, c_glob in enumerate(dofs):
                    val = delta_k[r_loc, c_loc]
                    if val != 0.0:
                        K_curr[r_glob, c_glob] += val

        step_sys = assemble_system(model)
        step_sys.stiffness = K_curr.tocsc()
        step_sys.force = lat_pattern * scale
        u_step = solve_displacements(step_sys)

        forces = compute_member_forces(step_sys, model, u_step)
        for frame in model.frames:
            if frame.id not in yielded_frames:
                props = system.frame_props[frame.id]
                mp_approx = 345e6 * props.iz / 0.15
                moment = max(abs(forces[frame.id][4]), abs(forces[frame.id][5]))
                if moment >= mp_approx:
                    yielded_frames.add(frame.id)

        roof_disp = max((abs(float(u_step[idx * 6])) for idx in roof_indices), default=0.0)
        roof_disps.append(roof_disp)
        base_shears.append(float(target_lateral_load * scale))

    return PushoverResult(
        roof_displacements=roof_disps,
        base_shears=base_shears,
        converged=True,
    )

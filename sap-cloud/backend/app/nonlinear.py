from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from sap_cloud_shared import StructuralModel

from .fea_kernel import (
    assemble_system,
    compute_member_forces,
    local_frame_stiffness,
    local_geometric_stiffness,
    solve_displacements,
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
        Kg = np.zeros((ndof, ndof))
        for frame in model.frames:
            i = system.joint_index[frame.joint_i_id]
            j = system.joint_index[frame.joint_j_id]
            dofs = list(range(i * 6, i * 6 + 6)) + list(range(j * 6, j * 6 + 6))
            axial = forces[frame.id][0]  # >0 tension, <0 compression
            kg_loc = local_geometric_stiffness(system.frame_lengths[frame.id], axial)
            t12 = system.frame_transforms[frame.id]
            Kg[np.ix_(dofs, dofs)] += t12.T @ kg_loc @ t12

        u_curr = solve_displacements(system, extra_stiffness=Kg)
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
        K_curr = system.stiffness.copy()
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
            K_curr[np.ix_(dofs, dofs)] += (0.05 * k_orig + 0.95 * k_hinged) - k_orig

        step_sys = assemble_system(model)
        step_sys.stiffness = K_curr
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

"""Repeatable solver scale benchmark for SAP-Cloud sparse assembly, spsolve, and eigsh modal analysis."""

from __future__ import annotations

import json
import os
import platform
import time

import numpy as np
import scipy

from app.fea_kernel import (
    assemble_system,
    compute_equilibrium_residual,
    modal_diagnostics,
    solve_displacements,
    solve_modal,
)
from sap_cloud_shared import StructuralModel


def build_3d_frame_grid(nx: int, ny: int, nz: int, bay_m: float = 6.0, story_m: float = 3.5) -> StructuralModel:
    joints = []
    for iz in range(nz + 1):
        for iy in range(ny + 1):
            for ix in range(nx + 1):
                joints.append({
                    "id": f"J_{ix}_{iy}_{iz}",
                    "position": [ix * bay_m, iy * bay_m, iz * story_m],
                    "restraint_id": "FIX" if iz == 0 else None,
                })

    frames = []
    for iz in range(1, nz + 1):
        for iy in range(ny + 1):
            for ix in range(nx + 1):
                frames.append({
                    "id": f"C_{ix}_{iy}_{iz}",
                    "joint_i_id": f"J_{ix}_{iy}_{iz - 1}",
                    "joint_j_id": f"J_{ix}_{iy}_{iz}",
                    "section_id": "W14X68",
                })
        for iy in range(ny + 1):
            for ix in range(nx):
                frames.append({
                    "id": f"BX_{ix}_{iy}_{iz}",
                    "joint_i_id": f"J_{ix}_{iy}_{iz}",
                    "joint_j_id": f"J_{ix + 1}_{iy}_{iz}",
                    "section_id": "W12X40",
                })
        for iy in range(ny):
            for ix in range(nx + 1):
                frames.append({
                    "id": f"BY_{ix}_{iy}_{iz}",
                    "joint_i_id": f"J_{ix}_{iy}_{iz}",
                    "joint_j_id": f"J_{ix}_{iy + 1}_{iz}",
                    "section_id": "W12X40",
                })

    joint_loads = [
        {
            "id": f"WL_{iy}_{nz}",
            "joint_id": f"J_0_{iy}_{nz}",
            "pattern_id": "DL",
            "values": [25_000.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        }
        for iy in range(ny + 1)
    ]

    return StructuralModel.model_validate({
        "name": f"3D Frame {nx}x{ny}x{nz}",
        "units": "SI",
        "materials": [{
            "id": "STEEL",
            "name": "Steel",
            "elastic_modulus": 200e9,
            "shear_modulus": 77e9,
            "poisson_ratio": 0.3,
            "density": 7850.0,
        }],
        "frame_sections": [
            {"kind": "w_shape", "id": "W14X68", "material_id": "STEEL", "designation": "W14X68"},
            {"kind": "w_shape", "id": "W12X40", "material_id": "STEEL", "designation": "W12X40"},
        ],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": joints,
        "frames": frames,
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD", "self_weight_multiplier": 1.0}],
        "joint_loads": joint_loads,
    })


def run_benchmark() -> dict:
    workloads = [(2, 2, 2), (3, 2, 5), (4, 3, 10)]
    results = []
    for nx, ny, nz in workloads:
        model = build_3d_frame_grid(nx, ny, nz)
        t0 = time.perf_counter()
        system = assemble_system(model)
        t_asm = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        u = solve_displacements(system)
        t_sol = (time.perf_counter() - t1) * 1000.0
        eq_res = compute_equilibrium_residual(system, u)

        t2 = time.perf_counter()
        freqs, _, _, shapes = solve_modal(system, max_modes=6)
        t_mod = (time.perf_counter() - t2) * 1000.0
        diag = modal_diagnostics(system, freqs, shapes)

        results.append({
            "grid": f"{nx}x{ny}x{nz}",
            "joints": len(model.joints),
            "frames": len(model.frames),
            "free_dofs": int(system.free_dofs.size),
            "k_nnz": int(system.stiffness.nnz),
            "assemble_ms": round(t_asm, 2),
            "spsolve_ms": round(t_sol, 2),
            "eigsh_modal_ms": round(t_mod, 2),
            "equilibrium_residual": eq_res,
            "f1_hz": round(freqs[0], 4) if freqs else 0.0,
            "max_eigenpair_residual": diag["max_eigenpair_residual"],
        })

    return {
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "numpy": np.__version__,
            "scipy": scipy.__version__,
        },
        "workloads": results,
    }


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2))

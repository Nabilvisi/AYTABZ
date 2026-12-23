"""Milestone M7 sparse mass & eigsh modal scale verification tests."""

import numpy as np
from scipy import sparse as sp
from scipy.linalg import eigh

from app.fea_kernel import (
    assemble_system,
    compute_equilibrium_residual,
    modal_diagnostics,
    solve_displacements,
    solve_modal,
)
from sap_cloud_shared import StructuralModel


def _multi_story_3d_frame(nx: int = 2, ny: int = 2, nz: int = 4) -> StructuralModel:
    joints = []
    for iz in range(nz + 1):
        for iy in range(ny + 1):
            for ix in range(nx + 1):
                joints.append({
                    "id": f"J_{ix}_{iy}_{iz}",
                    "position": [ix * 6.0, iy * 6.0, iz * 3.5],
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
    return StructuralModel.model_validate({
        "name": "Scale test 3D frame",
        "units": "SI",
        "materials": [{"id": "STEEL", "name": "Steel", "elastic_modulus": 200e9, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 7850.0}],
        "frame_sections": [
            {"kind": "w_shape", "id": "W14X68", "material_id": "STEEL", "designation": "W14X68"},
            {"kind": "w_shape", "id": "W12X40", "material_id": "STEEL", "designation": "W12X40"},
        ],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": joints,
        "frames": frames,
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD", "self_weight_multiplier": 1.0}],
    })


def test_sparse_mass_and_eigsh_match_dense_eigh_on_3d_frame() -> None:
    model = _multi_story_3d_frame(nx=2, ny=2, nz=4)  # 45 joints, 216 free DOFs (> 120 eigsh threshold)
    system = assemble_system(model)
    assert sp.isspmatrix_csc(system.stiffness)
    assert sp.isspmatrix_csc(system.mass)
    assert system.free_dofs.size > 120

    u = solve_displacements(system)
    assert compute_equilibrium_residual(system, u) < 1e-10

    freqs, _, _, shapes = solve_modal(system, max_modes=6)
    assert len(freqs) == 6
    diag = modal_diagnostics(system, freqs, shapes)
    assert diag["max_eigenpair_residual"] < 1e-7
    assert diag["max_orthogonality_error"] < 1e-7

    # Cross-check first 4 frequencies against dense eigh reference
    free = system.free_dofs
    k_dense = system.stiffness[free, :][:, free].toarray()
    m_dense = system.mass[free, :][:, free].toarray()
    eigvals, _ = eigh(k_dense, m_dense)
    f_dense = [float(np.sqrt(lam) / (2.0 * np.pi)) for lam in eigvals if lam > 1e-6][:4]
    for f_sp, f_dn in zip(freqs[:4], f_dense):
        assert abs(f_sp - f_dn) / f_dn < 1e-4

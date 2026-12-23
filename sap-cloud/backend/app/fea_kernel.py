from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from typing import Iterable
import warnings

import numpy as np
from scipy.linalg import eigh
from scipy import sparse as sp
from scipy.sparse.linalg import MatrixRankWarning, eigsh, spsolve

SOLVER_VERSION = "direct-stiffness-sparse-v1"

from sap_cloud_shared import (
    Area,
    AreaLoad,
    AreaSection,
    CircularSection,
    Frame,
    FrameLoad,
    IShapeSection,
    Joint,
    RectangularSection,
    StructuralModel,
    WShapeSection,
)

# Published AISC Shapes Database v15.0 W-shape properties in canonical SI:
# area [m^2], depth/bf/tf/tw [m], ix/iy/j [m^4], sx/zx [m^3], weight [N/m].
W_SHAPE_CATALOG: dict[str, dict[str, float]] = {
    "W8X18": {"area": 0.00339, "depth": 0.207, "ix": 2.58e-5, "iy": 3.32e-6, "j": 7.16e-8, "weight": 263.0, "bf": 0.13335, "tf": 0.008382, "tw": 0.005842, "sx": 0.0002490833728, "zx": 0.000278580088},
    "W8X24": {"area": 0.00455, "depth": 0.207, "ix": 3.44e-5, "iy": 7.62e-6, "j": 1.44e-7, "weight": 356.0, "bf": 0.1651, "tf": 0.01016, "tw": 0.006223, "sx": 0.0003424896376, "zx": 0.0003785411784},
    "W8X31": {"area": 0.00589, "depth": 0.203, "ix": 4.58e-5, "iy": 1.54e-5, "j": 2.23e-7, "weight": 452.0, "bf": 0.2032, "tf": 0.011049, "tw": 0.007239, "sx": 0.00045064426, "zx": 0.0004981667456},
    "W8X48": {"area": 0.00910, "depth": 0.216, "ix": 7.66e-5, "iy": 2.53e-5, "j": 8.16e-7, "weight": 701.0, "bf": 0.205994, "tf": 0.017399, "tw": 0.01016, "sx": 0.0007079211648, "zx": 0.000802966136},
    "W10X22": {"area": 0.00419, "depth": 0.259, "ix": 4.91e-5, "iy": 4.74e-6, "j": 9.95e-8, "weight": 321.0, "bf": 0.14605, "tf": 0.009144, "tw": 0.006096, "sx": 0.0003801798848, "zx": 0.000426063664},
    "W10X33": {"area": 0.00626, "depth": 0.247, "ix": 7.12e-5, "iy": 1.52e-5, "j": 2.42e-7, "weight": 484.0, "bf": 0.202184, "tf": 0.011049, "tw": 0.007366, "sx": 0.00057354724, "zx": 0.0006358180832},
    "W10X49": {"area": 0.00929, "depth": 0.254, "ix": 1.13e-4, "iy": 3.89e-5, "j": 5.79e-7, "weight": 715.0, "bf": 0.254, "tf": 0.014224, "tw": 0.008636, "sx": 0.0008947336944, "zx": 0.0009897786656},
    "W10X60": {"area": 0.01135, "depth": 0.259, "ix": 1.42e-4, "iy": 4.83e-5, "j": 1.03e-6, "weight": 876.0, "bf": 0.25654, "tf": 0.017272, "tw": 0.010668, "sx": 0.001093017169, "zx": 0.001222474974},
    "W12X26": {"area": 0.00494, "depth": 0.310, "ix": 8.49e-5, "iy": 7.20e-6, "j": 1.25e-7, "weight": 379.0, "bf": 0.164846, "tf": 0.009652, "tw": 0.005842, "sx": 0.0005473279376, "zx": 0.0006095987808},
    "W12X40": {"area": 0.00758, "depth": 0.303, "ix": 1.28e-4, "iy": 1.84e-5, "j": 3.97e-7, "weight": 587.0, "bf": 0.203454, "tf": 0.013081, "tw": 0.007493, "sx": 0.000843933796, "zx": 0.000934062648},
    "W12X53": {"area": 0.01006, "depth": 0.307, "ix": 1.77e-4, "iy": 3.99e-5, "j": 6.58e-7, "weight": 773.0, "bf": 0.254, "tf": 0.014605, "tw": 0.008763, "sx": 0.001156926718, "zx": 0.001276552286},
    "W12X65": {"area": 0.01232, "depth": 0.307, "ix": 2.22e-4, "iy": 7.24e-5, "j": 9.07e-7, "weight": 949.0, "bf": 0.3048, "tf": 0.015367, "tw": 0.009906, "sx": 0.001440422926, "zx": 0.001586267795},
    "W12X79": {"area": 0.01497, "depth": 0.315, "ix": 2.76e-4, "iy": 8.99e-5, "j": 1.60e-6, "weight": 1153.0, "bf": 0.30734, "tf": 0.018669, "tw": 0.011938, "sx": 0.001753415848, "zx": 0.001950060616},
    "W14X30": {"area": 0.00571, "depth": 0.351, "ix": 1.21e-4, "iy": 8.16e-6, "j": 1.58e-7, "weight": 438.0, "bf": 0.170942, "tf": 0.009779, "tw": 0.006858, "sx": 0.000688256688, "zx": 0.0007751081272},
    "W14X48": {"area": 0.00910, "depth": 0.350, "ix": 2.01e-4, "iy": 2.14e-5, "j": 6.03e-7, "weight": 701.0, "bf": 0.203962, "tf": 0.015113, "tw": 0.008636, "sx": 0.001150371893, "zx": 0.001284745818},
    "W14X61": {"area": 0.01155, "depth": 0.353, "ix": 2.66e-4, "iy": 4.45e-5, "j": 9.12e-7, "weight": 890.0, "bf": 0.254, "tf": 0.016383, "tw": 0.009525, "sx": 0.001509248594, "zx": 0.001671480528},
    "W14X68": {"area": 0.012903, "depth": 0.356, "ix": 3.0052e-4, "iy": 5.0364e-5, "j": 1.2529e-6, "weight": 992.4, "bf": 0.254, "tf": 0.018288, "tw": 0.010541, "sx": 0.001687867592, "zx": 0.00188451236},
    "W14X90": {"area": 0.01710, "depth": 0.356, "ix": 4.16e-4, "iy": 1.51e-4, "j": 1.69e-6, "weight": 1313.0, "bf": 0.3683, "tf": 0.018034, "tw": 0.011176, "sx": 0.002343350152, "zx": 0.002572769048},
    "W16X36": {"area": 0.00684, "depth": 0.404, "ix": 1.86e-4, "iy": 1.02e-5, "j": 2.27e-7, "weight": 525.0, "bf": 0.177546, "tf": 0.010922, "tw": 0.007493, "sx": 0.000925869116, "zx": 0.001048772096},
    "W16X57": {"area": 0.01080, "depth": 0.417, "ix": 3.15e-4, "iy": 1.80e-5, "j": 9.24e-7, "weight": 832.0, "bf": 0.180848, "tf": 0.018161, "tw": 0.010922, "sx": 0.001510887301, "zx": 0.00172064172},
    "W18X40": {"area": 0.00761, "depth": 0.455, "ix": 2.55e-4, "iy": 7.95e-6, "j": 3.37e-7, "weight": 584.0, "bf": 0.152908, "tf": 0.013335, "tw": 0.008001, "sx": 0.001120875178, "zx": 0.001284745818},
    "W18X50": {"area": 0.00948, "depth": 0.457, "ix": 3.33e-4, "iy": 1.67e-5, "j": 5.16e-7, "weight": 730.0, "bf": 0.1905, "tf": 0.014478, "tw": 0.009017, "sx": 0.00145680999, "zx": 0.001655093464},
    "W18X76": {"area": 0.01440, "depth": 0.463, "ix": 5.54e-4, "iy": 6.33e-5, "j": 1.18e-6, "weight": 1110.0, "bf": 0.2794, "tf": 0.017272, "tw": 0.010795, "sx": 0.002392511344, "zx": 0.002671091432},
    "W21X44": {"area": 0.00839, "depth": 0.526, "ix": 3.51e-4, "iy": 8.62e-6, "j": 3.20e-7, "weight": 642.0, "bf": 0.1651, "tf": 0.01143, "tw": 0.00889, "sx": 0.001337184422, "zx": 0.001563325906},
    "W21X62": {"area": 0.01181, "depth": 0.533, "ix": 5.54e-4, "iy": 2.39e-5, "j": 7.62e-7, "weight": 905.0, "bf": 0.209296, "tf": 0.015621, "tw": 0.01016, "sx": 0.002081157128, "zx": 0.002359737216},
    "W24X55": {"area": 0.01045, "depth": 0.599, "ix": 5.62e-4, "iy": 1.21e-5, "j": 4.91e-7, "weight": 803.0, "bf": 0.178054, "tf": 0.012827, "tw": 0.010033, "sx": 0.001868125296, "zx": 0.002195866576},
    "W24X68": {"area": 0.01297, "depth": 0.603, "ix": 7.62e-4, "iy": 2.93e-5, "j": 7.78e-7, "weight": 993.0, "bf": 0.227838, "tf": 0.014859, "tw": 0.010541, "sx": 0.002523607856, "zx": 0.002900510328},
    "W24X84": {"area": 0.01594, "depth": 0.612, "ix": 9.86e-4, "iy": 3.93e-5, "j": 1.54e-6, "weight": 1226.0, "bf": 0.229108, "tf": 0.019558, "tw": 0.011938, "sx": 0.003211864544, "zx": 0.003670702336},
    "W24X104": {"area": 0.01974, "depth": 0.612, "ix": 1.29e-3, "iy": 1.08e-4, "j": 1.96e-6, "weight": 1518.0, "bf": 0.32512, "tf": 0.01905, "tw": 0.0127, "sx": 0.004227862512, "zx": 0.004735861496},
}


@dataclass(frozen=True)
class FrameProps:
    area: float
    iy: float
    iz: float
    j: float
    elastic_modulus: float
    shear_modulus: float
    density: float
    shear_area_y: float = 0.0
    shear_area_z: float = 0.0


@dataclass
class AssembledSystem:
    joint_ids: list[str]
    joint_index: dict[str, int]
    stiffness: sp.csc_matrix
    mass: sp.csc_matrix
    force: np.ndarray
    restrained_dofs: set[int]
    free_dofs: np.ndarray
    frame_transforms: dict[str, np.ndarray]
    frame_local_k: dict[str, np.ndarray]
    frame_eq_local: dict[str, np.ndarray]
    frame_lengths: dict[str, float]
    frame_props: dict[str, FrameProps]


def compute_model_hash(model: StructuralModel) -> str:
    """Return deterministic SHA-256 hex digest of canonical model JSON."""
    canonical = json.dumps(
        model.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def utc_timestamp_now() -> str:
    """Return current ISO-8601 UTC timestamp."""
    return datetime.now(timezone.utc).isoformat()


def compute_equilibrium_residual(
    system: AssembledSystem,
    u: np.ndarray,
    extra_stiffness: sp.spmatrix | np.ndarray | None = None,
) -> float:
    """Return relative equilibrium residual ||K_ff * u_f - F_f||_2 / max(||F_f||_2, 1e-12)."""
    free = system.free_dofs
    if free.size == 0:
        return 0.0
    if extra_stiffness is None:
        K_mat = system.stiffness
    elif sp.issparse(extra_stiffness):
        K_mat = (system.stiffness + extra_stiffness).tocsc()
    else:
        K_mat = (system.stiffness + sp.csc_matrix(extra_stiffness)).tocsc()
    rhs = system.force[free]
    lhs = K_mat @ u
    res = lhs[free] - rhs
    denom = float(np.linalg.norm(rhs))
    return float(np.linalg.norm(res)) / max(denom, 1e-12)


def frame_properties(model: StructuralModel, section_id: str) -> FrameProps:
    section = next((item for item in model.frame_sections if item.id == section_id), None)
    if section is None:
        raise ValueError(f"Unknown frame section '{section_id}'")
    material = next((item for item in model.materials if item.id == section.material_id), None)
    if material is None:
        raise ValueError(f"Unknown material '{section.material_id}'")

    if isinstance(section, RectangularSection):
        b = section.width
        h = section.height
        area = b * h
        iz = b * h**3 / 12.0  # Strong axis (local 2-axis bending in 1-3 plane)
        iy = h * b**3 / 12.0  # Weak axis (local 3-axis bending in 1-2 plane)
        a_max, a_min = max(b, h), min(b, h)
        j = a_max * a_min**3 * (1.0 / 3.0 - 0.21 * (a_min / a_max) * (1.0 - (a_min / a_max) ** 4 / 12.0))
        asy = (5.0 / 6.0) * area
        asz = (5.0 / 6.0) * area
    elif isinstance(section, CircularSection):
        d = section.diameter
        area = float(np.pi * d**2 / 4.0)
        iz = float(np.pi * d**4 / 64.0)
        iy = iz
        j = float(np.pi * d**4 / 32.0)
        asy = 0.9 * area
        asz = 0.9 * area
    elif isinstance(section, IShapeSection):
        b = section.width
        d = section.depth
        tw = section.web_thickness
        tf = section.flange_thickness
        hw = max(1e-6, d - 2.0 * tf)
        area = 2.0 * b * tf + hw * tw
        iz = (b * d**3 - (b - tw) * hw**3) / 12.0
        iy = (2.0 * tf * b**3 + hw * tw**3) / 12.0
        j = (2.0 * b * tf**3 + hw * tw**3) / 3.0
        asz = d * tw
        asy = 2.0 * b * tf * (5.0 / 6.0)
    elif isinstance(section, WShapeSection):
        props = W_SHAPE_CATALOG.get(section.designation.upper(), W_SHAPE_CATALOG["W12X40"])
        area = props["area"]
        iz = props["ix"]
        iy = props["iy"]
        j = props["j"]
        d = props["depth"]
        tw = float(props.get("tw", d * 0.03))
        asz = d * tw
        asy = 0.5 * area
    else:
        area, iy, iz, j = 0.01, 1e-5, 1e-5, 1e-6
        asy = asz = 0.008

    return FrameProps(
        area=area,
        iy=iy,
        iz=iz,
        j=j,
        elastic_modulus=material.elastic_modulus,
        shear_modulus=material.shear_modulus,
        density=material.density,
        shear_area_y=asy,
        shear_area_z=asz,
    )


def frame_rotation_matrix(pos_i: np.ndarray, pos_j: np.ndarray) -> tuple[np.ndarray, float]:
    dx = pos_j - pos_i
    length = float(np.linalg.norm(dx))
    if length <= 0.0:
        raise ValueError("Zero-length frame element")
    e1 = dx / length
    z_axis = np.array([0.0, 0.0, 1.0])
    cross = np.cross(z_axis, e1)
    norm_cross = float(np.linalg.norm(cross))
    if norm_cross > 1e-8:
        e2 = cross / norm_cross
    else:
        e2 = np.array([0.0, 1.0, 0.0])
    e3 = np.cross(e1, e2)
    r3 = np.vstack([e1, e2, e3])
    t12 = np.zeros((12, 12))
    for block in range(4):
        s = block * 3
        t12[s : s + 3, s : s + 3] = r3
    return t12, length


def local_frame_stiffness(
    length: float,
    props: FrameProps,
    releases_i: list[bool],
    releases_j: list[bool],
    formulation: str = "euler_bernoulli",
) -> np.ndarray:
    L = length
    L2 = L * L
    L3 = L2 * L
    EA_L = props.elastic_modulus * props.area / L
    GJ_L = props.shear_modulus * props.j / L
    EI2 = props.elastic_modulus * props.iz  # bending in local 1-3 plane (about local 2)
    EI3 = props.elastic_modulus * props.iy  # bending in local 1-2 plane (about local 3)

    phi12 = 0.0
    phi13 = 0.0
    if formulation == "timoshenko":
        if props.shear_area_y > 0.0 and props.shear_modulus > 0.0:
            phi12 = (12.0 * EI3) / (props.shear_modulus * props.shear_area_y * L2)
        if props.shear_area_z > 0.0 and props.shear_modulus > 0.0:
            phi13 = (12.0 * EI2) / (props.shear_modulus * props.shear_area_z * L2)

    k = np.zeros((12, 12))
    # Axial (0, 6)
    k[0, 0] = k[6, 6] = EA_L
    k[0, 6] = k[6, 0] = -EA_L
    # Torsion (3, 9)
    k[3, 3] = k[9, 9] = GJ_L
    k[3, 9] = k[9, 3] = -GJ_L

    # Bending in local 1-2 plane (u2: 1, 7; r3: 5, 11)
    d12 = 1.0 + phi12
    k12 = np.array([
        [12 * EI3 / (d12 * L3), 6 * EI3 / (d12 * L2), -12 * EI3 / (d12 * L3), 6 * EI3 / (d12 * L2)],
        [6 * EI3 / (d12 * L2), (4 + phi12) * EI3 / (d12 * L), -6 * EI3 / (d12 * L2), (2 - phi12) * EI3 / (d12 * L)],
        [-12 * EI3 / (d12 * L3), -6 * EI3 / (d12 * L2), 12 * EI3 / (d12 * L3), -6 * EI3 / (d12 * L2)],
        [6 * EI3 / (d12 * L2), (2 - phi12) * EI3 / (d12 * L), -6 * EI3 / (d12 * L2), (4 + phi12) * EI3 / (d12 * L)],
    ])
    idx12 = [1, 5, 7, 11]
    k[np.ix_(idx12, idx12)] = k12

    # Bending in local 1-3 plane (u3: 2, 8; r2: 4, 10)
    d13 = 1.0 + phi13
    k13 = np.array([
        [12 * EI2 / (d13 * L3), -6 * EI2 / (d13 * L2), -12 * EI2 / (d13 * L3), -6 * EI2 / (d13 * L2)],
        [-6 * EI2 / (d13 * L2), (4 + phi13) * EI2 / (d13 * L), 6 * EI2 / (d13 * L2), (2 - phi13) * EI2 / (d13 * L)],
        [-12 * EI2 / (d13 * L3), 6 * EI2 / (d13 * L2), 12 * EI2 / (d13 * L3), 6 * EI2 / (d13 * L2)],
        [-6 * EI2 / (d13 * L2), (2 - phi13) * EI2 / (d13 * L), 6 * EI2 / (d13 * L2), (4 + phi13) * EI2 / (d13 * L)],
    ])
    idx13 = [2, 4, 8, 10]
    k[np.ix_(idx13, idx13)] = k13

    # Static condensation for end releases
    released = [idx for idx, flag in enumerate(releases_i) if flag] + [
        6 + idx for idx, flag in enumerate(releases_j) if flag
    ]
    if released:
        kept = [idx for idx in range(12) if idx not in released]
        k_rr = k[np.ix_(released, released)]
        k_kr = k[np.ix_(kept, released)]
        k_rk = k[np.ix_(released, kept)]
        k_kk = k[np.ix_(kept, kept)]
        try:
            condensed = k_kk - k_kr @ np.linalg.solve(k_rr, k_rk)
        except np.linalg.LinAlgError:
            condensed = k_kk - k_kr @ np.linalg.pinv(k_rr) @ k_rk
        k_new = np.zeros((12, 12))
        k_new[np.ix_(kept, kept)] = condensed
        k = k_new

    return k


def local_geometric_stiffness(length: float, axial_force: float) -> np.ndarray:
    """3D Euler-Bernoulli geometric stiffness matrix for P-Delta / buckling (N > 0 tension, N < 0 compression)."""
    L = length
    N = axial_force
    kg = np.zeros((12, 12))
    if abs(N) < 1e-12:
        return kg
    coeff = N / L
    # 1-2 plane (u2: 1, 7; r3: 5, 11)
    g12 = coeff * np.array([
        [6 / 5, L / 10, -6 / 5, L / 10],
        [L / 10, 2 * L * L / 15, -L / 10, -L * L / 30],
        [-6 / 5, -L / 10, 6 / 5, -L / 10],
        [L / 10, -L * L / 30, -L / 10, 2 * L * L / 15],
    ])
    idx12 = [1, 5, 7, 11]
    kg[np.ix_(idx12, idx12)] = g12

    # 1-3 plane (u3: 2, 8; r2: 4, 10)
    g13 = coeff * np.array([
        [6 / 5, -L / 10, -6 / 5, -L / 10],
        [-L / 10, 2 * L * L / 15, L / 10, -L * L / 30],
        [-6 / 5, L / 10, 6 / 5, L / 10],
        [-L / 10, -L * L / 30, L / 10, 2 * L * L / 15],
    ])
    idx13 = [2, 4, 8, 10]
    kg[np.ix_(idx13, idx13)] = g13
    return kg


def frame_equivalent_nodal_loads(length: float, loads: Iterable[tuple[FrameLoad, float]]) -> np.ndarray:
    """Return consistent 12-DOF local equivalent nodal load vector f_eq (so K*u = F_nodal + f_eq)."""
    L = length
    feq = np.zeros(12)
    for load, factor in loads:
        if factor == 0.0 or not load.values:
            continue
        val = float(load.values[0]) * factor
        if load.type == "distributed":
            if load.direction == "V3":
                # Uniform load w in +e3: nodal shear +wL/2, fixed-end moment M2: -wL^2/12 at i, +wL^2/12 at j
                feq[2] += val * L / 2.0
                feq[8] += val * L / 2.0
                feq[4] -= val * L * L / 12.0
                feq[10] += val * L * L / 12.0
            elif load.direction == "V2":
                feq[1] += val * L / 2.0
                feq[7] += val * L / 2.0
                feq[5] += val * L * L / 12.0
                feq[11] -= val * L * L / 12.0
            elif load.direction == "P":
                feq[0] += val * L / 2.0
                feq[6] += val * L / 2.0
        elif load.type == "point":
            a_rel = float(load.relative_positions[0]) if load.relative_positions else 0.5
            a_rel = min(1.0, max(0.0, a_rel))
            a = a_rel * L
            b = L - a
            if load.direction == "V3":
                feq[2] += val * b * b * (3 * a + b) / (L**3)
                feq[8] += val * a * a * (a + 3 * b) / (L**3)
                feq[4] -= val * a * b * b / (L * L)
                feq[10] += val * a * a * b / (L * L)
            elif load.direction == "V2":
                feq[1] += val * b * b * (3 * a + b) / (L**3)
                feq[7] += val * a * a * (a + 3 * b) / (L**3)
                feq[5] += val * a * b * b / (L * L)
                feq[11] -= val * a * a * b / (L * L)
            elif load.direction == "P":
                feq[0] += val * (1.0 - a_rel)
                feq[6] += val * a_rel
    return feq


def triangle_shell_kinematic_matrices(
    coords: list[np.ndarray],
) -> tuple[np.ndarray, float, np.ndarray, np.ndarray, np.ndarray]:
    p1, p2, p3 = coords
    v12 = p2 - p1
    v13 = p3 - p1
    normal = np.cross(v12, v13)
    area2 = float(np.linalg.norm(normal))
    if area2 <= 1e-12:
        raise ValueError("Degenerate zero-area shell triangle")
    e3 = normal / area2
    e1 = v12 / float(np.linalg.norm(v12))
    e2 = np.cross(e3, e1)
    r3 = np.vstack([e1, e2, e3])
    area = 0.5 * area2

    pts_2d = np.array([
        [0.0, 0.0],
        [float(np.dot(v12, e1)), float(np.dot(v12, e2))],
        [float(np.dot(v13, e1)), float(np.dot(v13, e2))],
    ])
    x1, y1 = pts_2d[0]
    x2, y2 = pts_2d[1]
    x3, y3 = pts_2d[2]
    b_mem = np.array([
        [y2 - y3, 0, y3 - y1, 0, y1 - y2, 0],
        [0, x3 - x2, 0, x1 - x3, 0, x2 - x1],
        [x3 - x2, y2 - y3, x1 - x3, y3 - y1, x2 - x1, y1 - y2],
    ]) / area2
    b_bend = np.array([
        [0, 0, y2 - y3, 0, 0, y3 - y1, 0, 0, y1 - y2],
        [0, -(x3 - x2), 0, 0, -(x1 - x3), 0, 0, -(x2 - x1), 0],
        [0, y2 - y3, -(x3 - x2), 0, y3 - y1, -(x1 - x3), 0, y1 - y2, -(x2 - x1)],
    ]) / area2
    dN_dx = np.array([y2 - y3, y3 - y1, y1 - y2]) / area2
    dN_dy = np.array([x3 - x2, x1 - x3, x2 - x1]) / area2
    b_shear = np.zeros((2, 9))
    for n in range(3):
        b_shear[0, 3 * n] = dN_dx[n]
        b_shear[0, 3 * n + 2] = 1.0 / 3.0
        b_shear[1, 3 * n] = dN_dy[n]
        b_shear[1, 3 * n + 1] = -1.0 / 3.0
    return r3, area, b_mem, b_bend, b_shear


def _assemble_triangle_shell(
    coords: list[np.ndarray],
    section: AreaSection,
    elastic_modulus: float,
    poisson_ratio: float,
    density: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Assemble 18x18 global stiffness and mass for a 3-node CST membrane + Mindlin plate triangle."""
    r3, area, b_mem, b_bend, b_shear = triangle_shell_kinematic_matrices(coords)
    E = elastic_modulus
    nu = poisson_ratio
    t = section.thickness
    d_mem = (E * t / (1.0 - nu**2)) * np.array([
        [1.0, nu, 0.0],
        [nu, 1.0, 0.0],
        [0.0, 0.0, (1.0 - nu) / 2.0],
    ])
    k_mem = area * (b_mem.T @ d_mem @ b_mem)

    # Mindlin plate bending (w, rx, ry) with selective reduced shear
    d_bend = (E * t**3 / (12.0 * (1.0 - nu**2))) * np.array([
        [1.0, nu, 0.0],
        [nu, 1.0, 0.0],
        [0.0, 0.0, (1.0 - nu) / 2.0],
    ])
    # Transverse shear at centroid
    G = E / (2.0 * (1.0 + nu))
    d_shear = (5.0 / 6.0) * G * t * np.eye(2)
    k_bend = area * (b_bend.T @ d_bend @ b_bend + b_shear.T @ d_shear @ b_shear)

    # Local 18x18 assembly
    k_loc = np.zeros((18, 18))
    mem_idx = [0, 1, 6, 7, 12, 13]
    bend_idx = [2, 3, 4, 8, 9, 10, 14, 15, 16]
    if section.type in ("shell", "membrane"):
        k_loc[np.ix_(mem_idx, mem_idx)] += k_mem
    if section.type in ("shell", "plate"):
        k_loc[np.ix_(bend_idx, bend_idx)] += k_bend
    # Drilling DOF stabilization
    drill = 1e-4 * E * t * area
    for n in range(3):
        k_loc[6 * n + 5, 6 * n + 5] += drill

    t18 = np.zeros((18, 18))
    for block in range(6):
        s = block * 3
        t18[s : s + 3, s : s + 3] = r3
    k_glob = t18.T @ k_loc @ t18

    nodal_mass = density * area * t / 3.0
    m_glob = np.zeros((18, 18))
    for n in range(3):
        for axis in range(3):
            m_glob[6 * n + axis, 6 * n + axis] = nodal_mass
        for rot in range(3, 6):
            m_glob[6 * n + rot, 6 * n + rot] = nodal_mass * area / 100.0
    return k_glob, m_glob, r3, area


def assemble_system(
    model: StructuralModel,
    pattern_factors: dict[str, float] | None = None,
) -> AssembledSystem:
    joint_ids = [joint.id for joint in model.joints]
    joint_index = {joint_id: idx for idx, joint_id in enumerate(joint_ids)}
    ndof = len(joint_ids) * 6
    K = sp.lil_matrix((ndof, ndof), dtype=float)
    M = sp.lil_matrix((ndof, ndof), dtype=float)
    F = np.zeros(ndof)

    # Default pattern factors = 1.0 for all patterns if none supplied
    if pattern_factors is None:
        active_patterns = {p.id: 1.0 for p in model.load_patterns}
    else:
        active_patterns = pattern_factors

    frame_loads_by_frame: dict[str, list[tuple[FrameLoad, float]]] = {}
    for load in model.frame_loads:
        factor = active_patterns.get(load.pattern_id, 1.0 if pattern_factors is None else 0.0)
        if factor != 0.0:
            frame_loads_by_frame.setdefault(load.frame_id, []).append((load, factor))

    frame_transforms: dict[str, np.ndarray] = {}
    frame_local_k: dict[str, np.ndarray] = {}
    frame_eq_local: dict[str, np.ndarray] = {}
    frame_lengths: dict[str, float] = {}
    frame_props_map: dict[str, FrameProps] = {}

    for frame in model.frames:
        i = joint_index[frame.joint_i_id]
        j = joint_index[frame.joint_j_id]
        pos_i = np.array(model.joints[i].position, dtype=float)
        pos_j = np.array(model.joints[j].position, dtype=float)
        t12, length = frame_rotation_matrix(pos_i, pos_j)
        props = frame_properties(model, frame.section_id)
        k_loc = local_frame_stiffness(
            length,
            props,
            frame.releases_i,
            frame.releases_j,
            formulation=getattr(frame, "formulation", "euler_bernoulli"),
        )
        k_glob = t12.T @ k_loc @ t12

        dof_indices = list(range(i * 6, i * 6 + 6)) + list(range(j * 6, j * 6 + 6))
        for r_loc, r_glob in enumerate(dof_indices):
            for c_loc, c_glob in enumerate(dof_indices):
                val = k_glob[r_loc, c_loc]
                if val != 0.0:
                    K[r_glob, c_glob] += val

        # Consistent lumped mass
        m_node = props.density * props.area * length / 2.0
        m_rot = m_node * (length * length) / 1200.0
        for node_idx in (i, j):
            for axis in range(3):
                M[node_idx * 6 + axis, node_idx * 6 + axis] += m_node
            for rot in range(3, 6):
                M[node_idx * 6 + rot, node_idx * 6 + rot] += max(m_rot, 1e-9)

        # Equivalent nodal loads from frame loads
        feq_loc = frame_equivalent_nodal_loads(length, frame_loads_by_frame.get(frame.id, []))
        if np.any(feq_loc):
            F[dof_indices] += t12.T @ feq_loc

        # Self weight if any active load pattern has self_weight_multiplier > 0
        sw_factor = sum(
            p.self_weight_multiplier * active_patterns.get(p.id, 0.0)
            for p in model.load_patterns
        )
        if sw_factor != 0.0:
            w_sw = props.density * props.area * 9.80665 * sw_factor
            r3 = t12[:3, :3]
            local_gravity = r3 @ np.array([0.0, 0.0, -w_sw])
            q_axial, q_v2, q_v3 = float(local_gravity[0]), float(local_gravity[1]), float(local_gravity[2])
            sw_local = np.zeros(12)
            sw_local[0] += q_axial * length / 2.0
            sw_local[6] += q_axial * length / 2.0
            sw_local[1] += q_v2 * length / 2.0
            sw_local[7] += q_v2 * length / 2.0
            sw_local[5] += q_v2 * length * length / 12.0
            sw_local[11] -= q_v2 * length * length / 12.0
            sw_local[2] += q_v3 * length / 2.0
            sw_local[8] += q_v3 * length / 2.0
            sw_local[4] -= q_v3 * length * length / 12.0
            sw_local[10] += q_v3 * length * length / 12.0
            F[dof_indices] += t12.T @ sw_local

        frame_transforms[frame.id] = t12
        frame_local_k[frame.id] = k_loc
        frame_eq_local[frame.id] = feq_loc
        frame_lengths[frame.id] = length
        frame_props_map[frame.id] = props

    # Area / Shell elements (triangulate quads into 2 triangles for robustness)
    area_sec_by_id = {sec.id: sec for sec in model.area_sections}
    mat_by_id = {mat.id: mat for mat in model.materials}
    area_loads_by_area: dict[str, float] = {}
    for aload in model.area_loads:
        factor = active_patterns.get(aload.pattern_id, 1.0 if pattern_factors is None else 0.0)
        if factor != 0.0 and aload.direction == "FZ":
            area_loads_by_area[aload.area_id] = area_loads_by_area.get(aload.area_id, 0.0) + aload.value * factor

    for area_elem in model.areas:
        sec = area_sec_by_id[area_elem.section_id]
        mat = mat_by_id[sec.material_id]
        j_indices = [joint_index[jid] for jid in area_elem.joint_ids]
        triangles = [j_indices[:3]] if len(j_indices) == 3 else [j_indices[:3], [j_indices[0], j_indices[2], j_indices[3]]]
        total_area = 0.0
        for tri in triangles:
            coords = [np.array(model.joints[idx].position, dtype=float) for idx in tri]
            k_tri, m_tri, _, tri_area = _assemble_triangle_shell(
                coords, sec, mat.elastic_modulus, mat.poisson_ratio, mat.density
            )
            total_area += tri_area
            tri_dofs = [idx * 6 + d for idx in tri for d in range(6)]
            for r_loc, r_glob in enumerate(tri_dofs):
                for c_loc, c_glob in enumerate(tri_dofs):
                    val = k_tri[r_loc, c_loc]
                    if val != 0.0:
                        K[r_glob, c_glob] += val
                    mval = m_tri[r_loc, c_loc]
                    if mval != 0.0:
                        M[r_glob, c_glob] += mval

        fz_pressure = area_loads_by_area.get(area_elem.id, 0.0)
        if fz_pressure != 0.0:
            nodal_fz = fz_pressure * total_area / len(j_indices)
            for idx in j_indices:
                F[idx * 6 + 2] += nodal_fz

    # Direct global nodal forces/moments from joint_loads
    for jload in model.joint_loads:
        factor = active_patterns.get(jload.pattern_id, 1.0 if pattern_factors is None else 0.0)
        if factor != 0.0:
            idx = joint_index[jload.joint_id]
            for d in range(6):
                F[idx * 6 + d] += float(jload.values[d]) * factor

    # Joint springs & explicit nodal masses
    spring_by_id = {sp.id: sp for sp in model.springs}
    restraint_by_id = {r.id: r for r in model.restraints}
    restrained_dofs: set[int] = set()
    for joint in model.joints:
        idx = joint_index[joint.id]
        if joint.spring_id and joint.spring_id in spring_by_id:
            for d, k_val in enumerate(spring_by_id[joint.spring_id].stiffness):
                K[idx * 6 + d, idx * 6 + d] += k_val
        if joint.mass:
            for d, m_val in enumerate(joint.mass):
                M[idx * 6 + d, idx * 6 + d] += m_val
        if joint.restraint_id and joint.restraint_id in restraint_by_id:
            for d, is_fixed in enumerate(restraint_by_id[joint.restraint_id].fixed):
                if is_fixed:
                    restrained_dofs.add(idx * 6 + d)

    # Rigid diaphragm kinematic coupling via high-stiffness sparse penalty links
    if model.diaphragms:
        k_diag_max = float(np.max(K.diagonal())) if ndof > 0 else 1.0
        k_pen = max(k_diag_max, 1e6) * 1e4
        for diaph in model.diaphragms:
            m_idx = joint_index[diaph.master_joint_id]
            xm, ym, zm = (float(v) for v in model.joints[m_idx].position)
            for s_id in diaph.joint_ids:
                if s_id == diaph.master_joint_id:
                    continue
                s_idx = joint_index[s_id]
                xs, ys, zs = (float(v) for v in model.joints[s_idx].position)
                constraints: list[list[tuple[int, float]]] = []
                if diaph.normal_axis == "Z":
                    dx, dy = xs - xm, ys - ym
                    constraints = [
                        [(s_idx * 6 + 0, 1.0), (m_idx * 6 + 0, -1.0), (m_idx * 6 + 5, dy)],
                        [(s_idx * 6 + 1, 1.0), (m_idx * 6 + 1, -1.0), (m_idx * 6 + 5, -dx)],
                        [(s_idx * 6 + 5, 1.0), (m_idx * 6 + 5, -1.0)],
                    ]
                elif diaph.normal_axis == "X":
                    dy, dz = ys - ym, zs - zm
                    constraints = [
                        [(s_idx * 6 + 1, 1.0), (m_idx * 6 + 1, -1.0), (m_idx * 6 + 3, dz)],
                        [(s_idx * 6 + 2, 1.0), (m_idx * 6 + 2, -1.0), (m_idx * 6 + 3, -dy)],
                        [(s_idx * 6 + 3, 1.0), (m_idx * 6 + 3, -1.0)],
                    ]
                else:  # "Y"
                    dx, dz = xs - xm, zs - zm
                    constraints = [
                        [(s_idx * 6 + 0, 1.0), (m_idx * 6 + 0, -1.0), (m_idx * 6 + 4, -dz)],
                        [(s_idx * 6 + 2, 1.0), (m_idx * 6 + 2, -1.0), (m_idx * 6 + 4, dx)],
                        [(s_idx * 6 + 4, 1.0), (m_idx * 6 + 4, -1.0)],
                    ]
                for row_terms in constraints:
                    for d_a, c_a in row_terms:
                        for d_b, c_b in row_terms:
                            K[d_a, d_b] += k_pen * c_a * c_b

    free_dofs = np.array(sorted(set(range(ndof)) - restrained_dofs), dtype=int)
    return AssembledSystem(
        joint_ids=joint_ids,
        joint_index=joint_index,
        stiffness=K.tocsc(),
        mass=M.tocsc(),
        force=F,
        restrained_dofs=restrained_dofs,
        free_dofs=free_dofs,
        frame_transforms=frame_transforms,
        frame_local_k=frame_local_k,
        frame_eq_local=frame_eq_local,
        frame_lengths=frame_lengths,
        frame_props=frame_props_map,
    )


def solve_displacements(
    system: AssembledSystem,
    extra_stiffness: sp.spmatrix | np.ndarray | None = None,
) -> np.ndarray:
    ndof = system.stiffness.shape[0]
    u = np.zeros(ndof)
    free = system.free_dofs
    if free.size == 0:
        return u
    if extra_stiffness is None:
        K_mat = system.stiffness
    elif sp.issparse(extra_stiffness):
        K_mat = (system.stiffness + extra_stiffness).tocsc()
    else:
        K_mat = (system.stiffness + sp.csc_matrix(extra_stiffness)).tocsc()
    K_ff = K_mat[free, :][:, free].tocsc()
    rhs = system.force[free]

    # Stabilize unrestrained zero-stiffness DOFs (e.g., rotational DOFs on pin-jointed trusses)
    diag = K_ff.diagonal()
    pos = diag[diag > 1e-12]
    reg = float(np.min(pos)) * 1e-6 if pos.size else 1.0
    zero_mask = np.abs(diag) <= 1e-12
    if np.any(zero_mask):
        reg_diag = np.where(zero_mask, reg, 0.0)
        K_ff = (K_ff + sp.diags(reg_diag, format="csc")).tocsc()

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", MatrixRankWarning)
        u_free = spsolve(K_ff, rhs)
    u_free = np.atleast_1d(np.asarray(u_free, dtype=float))
    has_rank_warning = any(issubclass(w.category, MatrixRankWarning) for w in caught)
    if has_rank_warning or not np.all(np.isfinite(u_free)):
        raise ValueError(
            "Singular or ill-conditioned stiffness matrix: check supports, connectivity, and member releases."
        )
    u[free] = u_free
    return u


def compute_member_forces(system: AssembledSystem, model: StructuralModel, u: np.ndarray) -> dict[str, list[float]]:
    forces: dict[str, list[float]] = {}
    for frame in model.frames:
        i = system.joint_index[frame.joint_i_id]
        j = system.joint_index[frame.joint_j_id]
        dofs = list(range(i * 6, i * 6 + 6)) + list(range(j * 6, j * 6 + 6))
        t12 = system.frame_transforms[frame.id]
        k_loc = system.frame_local_k[frame.id]
        feq_loc = system.frame_eq_local[frame.id]
        u_loc = t12 @ u[dofs]
        f_loc = k_loc @ u_loc - feq_loc
        # Return [P, V2, V3, T, M2, M3] at node i (internal force sign: tension/positive end force)
        forces[frame.id] = [
            float(-f_loc[0]),
            float(f_loc[1]),
            float(f_loc[2]),
            float(-f_loc[3]),
            float(f_loc[4]),
            float(f_loc[5]),
        ]
    return forces


def solve_modal(system: AssembledSystem, max_modes: int = 12) -> tuple[list[float], list[float], list[float], list[list[float]]]:
    free = system.free_dofs
    if free.size == 0:
        return [], [], [], []

    K_ff = system.stiffness[free, :][:, free].tocsc()
    M_ff = system.mass[free, :][:, free].tocsc()

    # Keep only DOFs with positive mass and positive stiffness for clean generalized eigensolve
    k_diag = K_ff.diagonal()
    m_diag = M_ff.diagonal()
    pos_k = k_diag[k_diag > 1e-12]
    reg_k = float(np.min(pos_k)) * 1e-6 if pos_k.size else 1.0
    if np.any(k_diag <= 1e-12):
        K_ff = (K_ff + sp.diags(np.where(k_diag <= 1e-12, reg_k, 0.0), format="csc")).tocsc()
    if np.any(m_diag <= 1e-12):
        M_ff = (M_ff + sp.diags(np.where(m_diag <= 1e-12, 1e-9, 0.0), format="csc")).tocsc()

    if free.size > 120 and max_modes < free.size - 1:
        k_req = min(max_modes + 4, free.size - 2)
        try:
            eigvals, eigvecs = eigsh(K_ff, k=k_req, M=M_ff, sigma=0.0, which="LM")
            order = np.argsort(eigvals)
            eigvals = np.real(eigvals[order])
            eigvecs = np.real(eigvecs[:, order])
        except Exception:
            eigvals, eigvecs = eigh(K_ff.toarray(), M_ff.toarray())
    else:
        eigvals, eigvecs = eigh(K_ff.toarray(), M_ff.toarray())
    # Filter physical rigid-body/numerical zero modes
    valid = [idx for idx, lam in enumerate(eigvals) if lam > 1e-6]
    valid = valid[:max_modes]

    ndof = system.stiffness.shape[0]
    frequencies: list[float] = []
    periods: list[float] = []
    participation: list[float] = []
    mode_shapes: list[list[float]] = []

    # Influence vector for X-direction translational mass participation
    r_x = np.zeros(ndof)
    for j_idx in range(len(system.joint_ids)):
        r_x[j_idx * 6] = 1.0
    r_free = r_x[free]
    total_mass_x = float(r_free @ M_ff @ r_free)

    for idx in valid:
        omega = float(np.sqrt(eigvals[idx]))
        freq = omega / (2.0 * np.pi)
        frequencies.append(freq)
        periods.append(1.0 / freq if freq > 0 else 0.0)

        phi = eigvecs[:, idx]
        gen_mass = float(phi @ M_ff @ phi)
        if total_mass_x > 1e-12 and gen_mass > 1e-12:
            gamma = float(phi @ M_ff @ r_free) / gen_mass
            ratio = 100.0 * (gamma * gamma * gen_mass) / total_mass_x
        else:
            ratio = 0.0
        participation.append(float(min(100.0, max(0.0, ratio))))

        full_shape = np.zeros(ndof)
        max_amp = float(np.max(np.abs(phi))) or 1.0
        full_shape[free] = phi / max_amp
        mode_shapes.append(full_shape.tolist())

    return frequencies, periods, participation, mode_shapes


def modal_diagnostics(
    system: AssembledSystem,
    frequencies: list[float],
    mode_shapes: list[list[float]],
) -> dict[str, float | str]:
    """Compute eigenpair residual and mass-orthogonality diagnostics on free DOFs."""
    free = system.free_dofs
    if free.size == 0 or not frequencies or not mode_shapes:
        return {
            "max_eigenpair_residual": 0.0,
            "max_orthogonality_error": 0.0,
            "mass_formulation": "lumped",
        }
    K_ff = system.stiffness[free, :][:, free].tocsc()
    M_ff = system.mass[free, :][:, free].tocsc()
    m_diag = M_ff.diagonal()
    if np.any(m_diag <= 1e-12):
        M_ff = (M_ff + sp.diags(np.where(m_diag <= 1e-12, 1e-9, 0.0), format="csc")).tocsc()

    max_res = 0.0
    phis: list[np.ndarray] = []
    for freq, full_shape in zip(frequencies, mode_shapes):
        phi = np.asarray(full_shape, dtype=float)[free]
        phis.append(phi)
        omega2 = (2.0 * np.pi * float(freq)) ** 2
        k_phi = K_ff @ phi
        m_phi = omega2 * (M_ff @ phi)
        denom = max(float(np.linalg.norm(k_phi)), float(np.linalg.norm(m_phi)), 1e-12)
        res = float(np.linalg.norm(k_phi - m_phi)) / denom
        if res > max_res:
            max_res = res

    max_ortho = 0.0
    n_modes = len(phis)
    for i in range(n_modes):
        mii = float(phis[i] @ M_ff @ phis[i])
        if mii <= 1e-18:
            continue
        for j in range(i + 1, n_modes):
            mjj = float(phis[j] @ M_ff @ phis[j])
            if mjj <= 1e-18:
                continue
            mij = abs(float(phis[i] @ M_ff @ phis[j]))
            err = mij / float(np.sqrt(mii * mjj))
            if err > max_ortho:
                max_ortho = err

    return {
        "max_eigenpair_residual": float(max_res),
        "max_orthogonality_error": float(max_ortho),
        "mass_formulation": "lumped",
    }

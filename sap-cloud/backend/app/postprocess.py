from __future__ import annotations

import numpy as np

from sap_cloud_shared import StructuralModel

from .fea_kernel import AssembledSystem, triangle_shell_kinematic_matrices


def first_static_case(model: StructuralModel) -> tuple[str | None, dict[str, float] | None]:
    """Return (case_id, pattern_factors) for the first linear_static load case, or (None, None)."""
    for load_case in model.load_cases:
        if load_case.type == "linear_static":
            return load_case.id, dict(load_case.load_patterns)
    return None, None


def load_factor_for(pattern_id: str, pattern_factors: dict[str, float] | None) -> float:
    if pattern_factors is None:
        return 1.0
    return float(pattern_factors.get(pattern_id, 0.0))


def _transverse_point_disp(x: float, L: float, P: float, a: float, EI: float) -> float:
    """Fixed-fixed beam deflection due to transverse point load P at position a (same direction as P)."""
    if EI <= 0.0 or L <= 0.0 or abs(P) == 0.0:
        return 0.0
    b = L - a
    if a <= 0.0 or b <= 0.0:
        return 0.0
    if x <= a:
        return P * b * b * x * x * (3.0 * a * L - (3.0 * a + b) * x) / (6.0 * EI * L**3)
    xr = L - x
    return P * a * a * xr * xr * (3.0 * b * L - (3.0 * b + a) * xr) / (6.0 * EI * L**3)


def _axial_point_disp(x: float, L: float, P: float, a: float, EA: float) -> float:
    """Fixed-fixed bar axial displacement due to axial point load P at position a."""
    if EA <= 0.0 or L <= 0.0 or abs(P) == 0.0:
        return 0.0
    b = L - a
    if x <= a:
        return P * b * x / (EA * L)
    return P * a * (L - x) / (EA * L)


def member_stations(
    system: AssembledSystem,
    model: StructuralModel,
    u: np.ndarray,
    pattern_factors: dict[str, float] | None,
    n_stations: int = 11,
    include_member_loads: bool = True,
    include_forces: bool = True,
    load_scale: float = 1.0,
) -> dict[str, dict]:
    """Evaluate internal force diagrams and/or global station displacements along each frame."""
    n_stations = max(2, n_stations)
    out: dict[str, dict] = {}

    for frame in model.frames:
        i = system.joint_index[frame.joint_i_id]
        j = system.joint_index[frame.joint_j_id]
        dofs = list(range(i * 6, i * 6 + 6)) + list(range(j * 6, j * 6 + 6))
        L = system.frame_lengths[frame.id]
        t12 = system.frame_transforms[frame.id]
        r3 = t12[:3, :3]
        props = system.frame_props[frame.id]
        u_loc = t12 @ u[dofs]

        k_loc = system.frame_local_k[frame.id]
        feq_loc = system.frame_eq_local[frame.id] * load_scale
        f = k_loc @ u_loc - feq_loc

        w_p = 0.0
        w_v2 = 0.0
        w_v3 = 0.0
        pts_p: list[tuple[float, float]] = []
        pts_v2: list[tuple[float, float]] = []
        pts_v3: list[tuple[float, float]] = []

        if include_member_loads:
            for load in model.frame_loads:
                if load.frame_id != frame.id or not load.values:
                    continue
                if load.type == "temperature" or load.direction not in ("P", "V2", "V3"):
                    continue
                factor = load_factor_for(load.pattern_id, pattern_factors) * load_scale
                if factor == 0.0:
                    continue
                val = float(load.values[0]) * factor
                if load.type == "distributed":
                    if load.direction == "P":
                        w_p += val
                    elif load.direction == "V2":
                        w_v2 += val
                    elif load.direction == "V3":
                        w_v3 += val
                elif load.type == "point":
                    a_rel = float(load.relative_positions[0]) if load.relative_positions else 0.5
                    a_rel = min(1.0, max(0.0, a_rel))
                    a = a_rel * L
                    if load.direction == "P":
                        pts_p.append((a, val))
                    elif load.direction == "V2":
                        pts_v2.append((a, val))
                    elif load.direction == "V3":
                        pts_v3.append((a, val))

        xi_set = {k / (n_stations - 1) for k in range(n_stations)}
        eps = 1e-6
        for a, _ in pts_p + pts_v2 + pts_v3:
            xi_set.add(min(1.0, max(0.0, (a - eps) / L)))
            xi_set.add(min(1.0, max(0.0, (a + eps) / L)))
        xis = sorted(xi_set)
        xs = [xi * L for xi in xis]

        EA = props.elastic_modulus * props.area
        EI2 = props.elastic_modulus * props.iz  # bending in local 1-3 plane (u3, r2)
        EI3 = props.elastic_modulus * props.iy  # bending in local 1-2 plane (u2, r3)

        hinged_axial = bool(frame.releases_i[0] or frame.releases_j[0])
        hinged_13 = bool(frame.releases_i[4] or frame.releases_j[4])
        hinged_12 = bool(frame.releases_i[5] or frame.releases_j[5])

        disps: list[list[float]] = []
        p_list: list[float] = []
        v2_list: list[float] = []
        v3_list: list[float] = []
        t_list: list[float] = []
        m2_list: list[float] = []
        m3_list: list[float] = []

        f0, f1, f2, f3, f4, f5 = (float(f[k]) for k in range(6))

        for xi, x in zip(xis, xs):
            if include_forces:
                sp = sum(val for a, val in pts_p if a < x)
                s2 = sum(val for a, val in pts_v2 if a < x)
                s3 = sum(val for a, val in pts_v3 if a < x)
                sm2 = sum(val * (x - a) for a, val in pts_v3 if a < x)
                sm3 = sum(val * (x - a) for a, val in pts_v2 if a < x)

                p_list.append(-(f0 + w_p * x + sp))
                v2_list.append(f1 + w_v2 * x + s2)
                v3_list.append(f2 + w_v3 * x + s3)
                t_list.append(-f3)
                m2_list.append(f4 + f2 * x + 0.5 * w_v3 * x * x + sm2)
                m3_list.append(f5 - f1 * x - 0.5 * w_v2 * x * x - sm3)

            # Local displacement interpolation
            n1 = 1.0 - 3.0 * xi * xi + 2.0 * xi * xi * xi
            n2 = L * (xi - 2.0 * xi * xi + xi * xi * xi)
            n3 = 3.0 * xi * xi - 2.0 * xi * xi * xi
            n4 = L * (-xi * xi + xi * xi * xi)

            u1 = (1.0 - xi) * float(u_loc[0]) + xi * float(u_loc[6])
            if include_member_loads and not hinged_axial and EA > 0.0:
                u1 += w_p * x * (L - x) / (2.0 * EA)
                for a, val in pts_p:
                    u1 += _axial_point_disp(x, L, val, a, EA)

            if hinged_13:
                w = (1.0 - xi) * float(u_loc[2]) + xi * float(u_loc[8])
            else:
                w = (
                    n1 * float(u_loc[2])
                    + n2 * (-float(u_loc[4]))
                    + n3 * float(u_loc[8])
                    + n4 * (-float(u_loc[10]))
                )
                if include_member_loads and EI2 > 0.0:
                    w += w_v3 * x * x * (L - x) ** 2 / (24.0 * EI2)
                    for a, val in pts_v3:
                        w += _transverse_point_disp(x, L, val, a, EI2)

            if hinged_12:
                v = (1.0 - xi) * float(u_loc[1]) + xi * float(u_loc[7])
            else:
                v = (
                    n1 * float(u_loc[1])
                    + n2 * float(u_loc[5])
                    + n3 * float(u_loc[7])
                    + n4 * float(u_loc[11])
                )
                if include_member_loads and EI3 > 0.0:
                    v += w_v2 * x * x * (L - x) ** 2 / (24.0 * EI3)
                    for a, val in pts_v2:
                        v += _transverse_point_disp(x, L, val, a, EI3)

            g_disp = r3.T @ np.array([u1, v, w])
            disps.append([float(g_disp[0]), float(g_disp[1]), float(g_disp[2])])

        entry: dict = {"xi": xis, "x": xs, "disp": disps}
        if include_forces:
            entry.update({
                "P": p_list,
                "V2": v2_list,
                "V3": v3_list,
                "T": t_list,
                "M2": m2_list,
                "M3": m3_list,
            })
        out[frame.id] = entry

    return out


def design_demands(stations: dict[str, dict]) -> dict[str, dict[str, float]]:
    """Extract envelope axial, moment, and shear design demands along each frame."""
    demands: dict[str, dict[str, float]] = {}
    for frame_id, st in stations.items():
        p_vals = st.get("P", [0.0])
        v2_vals = st.get("V2", [0.0])
        v3_vals = st.get("V3", [0.0])
        m2_vals = st.get("M2", [0.0])
        m3_vals = st.get("M3", [0.0])

        axial = max(p_vals, key=lambda val: abs(val)) if p_vals else 0.0
        moment = max((max(abs(a), abs(b)) for a, b in zip(m2_vals, m3_vals)), default=0.0)
        shear = max((max(abs(a), abs(b)) for a, b in zip(v2_vals, v3_vals)), default=0.0)
        demands[frame_id] = {
            "axial": float(axial),
            "moment": float(moment),
            "shear": float(shear),
        }
    return demands


def area_stress_centroids(
    system: AssembledSystem,
    model: StructuralModel,
    u: np.ndarray,
) -> dict[str, dict[str, float]]:
    """Recover centroid membrane, bending, and transverse-shear resultants for shell areas."""
    out: dict[str, dict[str, float]] = {}
    joint_by_id = {joint.id: joint for joint in model.joints}
    section_by_id = {section.id: section for section in model.area_sections}
    material_by_id = {material.id: material for material in model.materials}
    for area in model.areas:
        joint_ids = area.joint_ids[:4]
        if len(joint_ids) not in (3, 4) or any(joint_id not in joint_by_id for joint_id in joint_ids):
            continue
        section = section_by_id.get(area.section_id)
        material = material_by_id.get(section.material_id) if section else None
        if section is None or material is None:
            continue
        E = float(material.elastic_modulus)
        nu = float(material.poisson_ratio)
        thickness = float(section.thickness)
        G = E / (2.0 * (1.0 + nu))
        d_mem = (E * thickness / (1.0 - nu**2)) * np.array([
            [1.0, nu, 0.0],
            [nu, 1.0, 0.0],
            [0.0, 0.0, (1.0 - nu) / 2.0],
        ])
        d_bend = (E * thickness**3 / (12.0 * (1.0 - nu**2))) * np.array([
            [1.0, nu, 0.0],
            [nu, 1.0, 0.0],
            [0.0, 0.0, (1.0 - nu) / 2.0],
        ])
        d_shear = (5.0 / 6.0) * G * thickness * np.eye(2)
        tri_indices = [(0, 1, 2)] if len(joint_ids) == 3 else [(0, 1, 2), (0, 2, 3)]
        weighted: dict[str, float] = {}
        total_area = 0.0
        reference_r3: np.ndarray | None = None
        for tri in tri_indices:
            tri_ids = [joint_ids[index] for index in tri]
            coords = [np.asarray(joint_by_id[joint_id].position, dtype=float) for joint_id in tri_ids]
            try:
                r3, tri_area, b_mem, b_bend, b_shear = triangle_shell_kinematic_matrices(coords)
            except ValueError:
                continue
            if reference_r3 is None:
                reference_r3 = r3
            local_to_area = reference_r3[:2, :] @ r3[:2, :].T
            local_u = np.zeros(18)
            for node_index, joint_id in enumerate(tri_ids):
                global_u = u[system.joint_index[joint_id] * 6 : system.joint_index[joint_id] * 6 + 6]
                local_u[node_index * 6 : node_index * 6 + 3] = r3 @ global_u[:3]
                local_u[node_index * 6 + 3 : node_index * 6 + 6] = r3 @ global_u[3:6]

            s11 = s22 = tau12 = 0.0
            if section.type in ("shell", "membrane"):
                membrane_dofs = local_u[[0, 1, 6, 7, 12, 13]]
                membrane_stress = (d_mem @ (b_mem @ membrane_dofs)) / thickness
                membrane_tensor = np.array([
                    [membrane_stress[0], membrane_stress[2]],
                    [membrane_stress[2], membrane_stress[1]],
                ])
                area_membrane_tensor = local_to_area @ membrane_tensor @ local_to_area.T
                s11, s22, tau12 = (
                    float(area_membrane_tensor[0, 0]),
                    float(area_membrane_tensor[1, 1]),
                    float(area_membrane_tensor[0, 1]),
                )

            m11 = m22 = m12 = v13 = v23 = 0.0
            if section.type in ("shell", "plate"):
                bending_dofs = local_u[[2, 3, 4, 8, 9, 10, 14, 15, 16]]
                moments = d_bend @ (b_bend @ bending_dofs)
                shears = d_shear @ (b_shear @ bending_dofs)
                moment_tensor = np.array([[moments[0], moments[2]], [moments[2], moments[1]]])
                area_moment_tensor = local_to_area @ moment_tensor @ local_to_area.T
                area_shears = local_to_area @ shears
                m11, m22, m12 = (
                    float(area_moment_tensor[0, 0]),
                    float(area_moment_tensor[1, 1]),
                    float(area_moment_tensor[0, 1]),
                )
                v13, v23 = (float(value) for value in area_shears)

            face_bending_scale = 6.0 / (thickness * thickness)
            s11_top, s11_bottom = s11 + face_bending_scale * m11, s11 - face_bending_scale * m11
            s22_top, s22_bottom = s22 + face_bending_scale * m22, s22 - face_bending_scale * m22
            tau_top, tau_bottom = tau12 + face_bending_scale * m12, tau12 - face_bending_scale * m12
            vm = float(np.sqrt(s11 * s11 - s11 * s22 + s22 * s22 + 3.0 * tau12 * tau12))
            vm_top = float(np.sqrt(s11_top * s11_top - s11_top * s22_top + s22_top * s22_top + 3.0 * tau_top * tau_top))
            vm_bottom = float(np.sqrt(s11_bottom * s11_bottom - s11_bottom * s22_bottom + s22_bottom * s22_bottom + 3.0 * tau_bottom * tau_bottom))
            result = {
                "S11": s11,
                "S22": s22,
                "S11_top": s11_top,
                "S11_bottom": s11_bottom,
                "S22_top": s22_top,
                "S22_bottom": s22_bottom,
                "M11": m11,
                "M22": m22,
                "M12": m12,
                "V13": v13,
                "V23": v23,
                "von_mises": vm,
                "von_mises_top": vm_top,
                "von_mises_bottom": vm_bottom,
            }
            total_area += tri_area
            for key, value in result.items():
                weighted[key] = weighted.get(key, 0.0) + tri_area * value
        if total_area > 0.0:
            out[area.id] = {key: value / total_area for key, value in weighted.items()}
    return out

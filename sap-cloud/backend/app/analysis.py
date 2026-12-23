from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict

from sap_cloud_shared import StructuralModel

from .fea_kernel import (
    SOLVER_VERSION,
    assemble_system,
    compute_equilibrium_residual,
    compute_member_forces,
    compute_model_hash,
    modal_diagnostics,
    solve_displacements,
    solve_modal,
    utc_timestamp_now,
)


from .postprocess import area_stress_centroids, first_static_case, member_stations


class LinearStaticResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    displacements: dict[str, list[float]]
    reactions: dict[str, list[float]]
    member_forces: dict[str, list[float]]
    combinations: dict[str, dict[str, list[float]]] = {}
    model_hash: str = ""
    solver_version: str = SOLVER_VERSION
    units: str = "SI"
    equilibrium_residual: float = 0.0
    timestamp_utc: str = ""


class LinearStaticDetailedResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    load_case_id: str | None = None
    displacements: dict[str, list[float]]
    reactions: dict[str, list[float]]
    member_forces: dict[str, list[float]]
    member_stations: dict[str, dict]
    max_displacement_m: float
    max_displacement_joint: str | None = None
    case_results: dict[str, dict] = {}
    combinations: dict[str, dict] = {}
    governing_envelope: dict[str, dict] = {}
    story_drifts: list[dict] = []
    area_stresses: dict[str, dict[str, float]] = {}
    model_hash: str = ""
    solver_version: str = SOLVER_VERSION
    units: str = "SI"
    equilibrium_residual: float = 0.0
    timestamp_utc: str = ""


class SpectrumResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    periods: list[float]
    frequencies: list[float]
    participation_ratios: list[float]
    pseudo_accelerations: list[float]
    srss_base_shear: float = 0.0
    base_shear: float = 0.0
    combination_method: str = "SRSS"
    damping_ratio: float = 0.05


def _solve_case(
    model: StructuralModel,
    pattern_factors: dict[str, float] | None = None,
) -> tuple[dict[str, list[float]], dict[str, list[float]], dict[str, list[float]], float]:
    system = assemble_system(model, pattern_factors)
    u = solve_displacements(system)
    reactions = system.stiffness @ u - system.force
    residual = compute_equilibrium_residual(system, u)
    displacements_by_joint = {
        joint_id: u[idx * 6 : idx * 6 + 6].tolist()
        for joint_id, idx in system.joint_index.items()
    }
    reactions_by_joint = {
        joint_id: reactions[idx * 6 : idx * 6 + 6].tolist()
        for joint_id, idx in system.joint_index.items()
    }
    member_forces = compute_member_forces(system, model, u)
    return displacements_by_joint, reactions_by_joint, member_forces, residual


def linear_static(model: StructuralModel) -> LinearStaticResult:
    model_hash = compute_model_hash(model)
    ts = utc_timestamp_now()
    if not model.load_cases:
        displacements, reactions, member_forces, residual = _solve_case(model, None)
        return LinearStaticResult(
            displacements=displacements,
            reactions=reactions,
            member_forces=member_forces,
            combinations={},
            model_hash=model_hash,
            solver_version=SOLVER_VERSION,
            units="SI",
            equilibrium_residual=residual,
            timestamp_utc=ts,
        )

    case_results: dict[str, tuple[dict[str, list[float]], dict[str, list[float]], dict[str, list[float]], float]] = {}
    for load_case in model.load_cases:
        if load_case.type == "linear_static":
            case_results[load_case.id] = _solve_case(model, load_case.load_patterns)

    if not case_results:
        displacements, reactions, member_forces, residual = _solve_case(model, None)
        return LinearStaticResult(
            displacements=displacements,
            reactions=reactions,
            member_forces=member_forces,
            combinations={},
            model_hash=model_hash,
            solver_version=SOLVER_VERSION,
            units="SI",
            equilibrium_residual=residual,
            timestamp_utc=ts,
        )

    first_case_id = next(iter(case_results))
    base_disp, base_react, base_forces, base_residual = case_results[first_case_id]
    envelopes: dict[str, dict[str, list[float]]] = {}

    for combo in model.combinations:
        combo_disp = {jid: [0.0] * 6 for jid in base_disp}
        for case_id, factor in combo.factors.items():
            if case_id in case_results:
                c_disp = case_results[case_id][0]
                for jid, vals in c_disp.items():
                    combo_disp[jid] = [combo_disp[jid][d] + factor * vals[d] for d in range(6)]
        if combo_disp:
            max_joint = max(combo_disp, key=lambda j: float(np.linalg.norm(combo_disp[j][:3])))
            envelopes[combo.id] = {"displacements": combo_disp[max_joint]}

    return LinearStaticResult(
        displacements=base_disp,
        reactions=base_react,
        member_forces=base_forces,
        combinations=envelopes,
        model_hash=model_hash,
        solver_version=SOLVER_VERSION,
        units="SI",
        equilibrium_residual=base_residual,
        timestamp_utc=ts,
    )


def _story_drifts(model: StructuralModel, displacements: dict[str, list[float]], limit: float = 0.020) -> list[dict]:
    joint_map = {joint.id: joint for joint in model.joints}
    elevations = sorted({round(float(joint.position[2]), 6) for joint in model.joints})
    if len(elevations) < 2:
        return []
    rows: list[dict] = []
    for level_idx in range(1, len(elevations)):
        z0, z1 = elevations[level_idx - 1], elevations[level_idx]
        h = z1 - z0
        if h <= 0:
            continue
        def max_delta(z: float) -> float:
            vals = [
                float(np.linalg.norm(displacements[joint.id][:2]))
                for joint in model.joints
                if abs(float(joint.position[2]) - z) <= 1e-6
            ]
            return max(vals, default=0.0)
        delta_upper = max_delta(z1)
        delta_lower = max_delta(z0)
        ratio = abs(delta_upper - delta_lower) / h
        rows.append({
            "story": level_idx,
            "elevation_m": z1,
            "height_m": h,
            "drift_ratio": float(ratio),
            "limit": float(limit),
            "status": "PASS" if ratio <= limit else "FAIL",
        })
    return rows


def linear_static_detailed(model: StructuralModel, n_stations: int = 11) -> LinearStaticDetailedResult:
    case_results: dict[str, dict] = {}
    base_case_id: str | None = None
    base_displacements: dict[str, list[float]] = {}
    base_reactions: dict[str, list[float]] = {}
    base_forces: dict[str, list[float]] = {}
    base_stations: dict[str, dict] = {}
    base_residual = 0.0

    for load_case in model.load_cases:
        if load_case.type != "linear_static":
            continue
        system = assemble_system(model, dict(load_case.load_patterns))
        u = solve_displacements(system)
        reactions_vec = system.stiffness @ u - system.force
        residual = compute_equilibrium_residual(system, u)
        displacements = {
            joint_id: u[idx * 6 : idx * 6 + 6].tolist()
            for joint_id, idx in system.joint_index.items()
        }
        reactions = {
            joint_id: reactions_vec[idx * 6 : idx * 6 + 6].tolist()
            for joint_id, idx in system.joint_index.items()
        }
        forces = compute_member_forces(system, model, u)
        stations = member_stations(
            system,
            model,
            u,
            dict(load_case.load_patterns),
            n_stations=n_stations,
            include_member_loads=True,
            include_forces=True,
        )
        area_stresses = area_stress_centroids(system, model, u)
        case_results[load_case.id] = {
            "displacements": displacements,
            "reactions": reactions,
            "member_forces": forces,
            "member_stations": stations,
            "area_stresses": area_stresses,
            "equilibrium_residual": residual,
        }
        if base_case_id is None:
            base_case_id = load_case.id
            base_displacements, base_reactions, base_forces, base_stations = displacements, reactions, forces, stations
            base_residual = residual

    if base_case_id is None:
        base_case_id, pattern_factors = first_static_case(model)
        system = assemble_system(model, pattern_factors)
        u = solve_displacements(system)
        reactions_vec = system.stiffness @ u - system.force
        base_residual = compute_equilibrium_residual(system, u)
        base_displacements = {jid: u[idx * 6 : idx * 6 + 6].tolist() for jid, idx in system.joint_index.items()}
        base_reactions = {jid: reactions_vec[idx * 6 : idx * 6 + 6].tolist() for jid, idx in system.joint_index.items()}
        base_forces = compute_member_forces(system, model, u)
        base_stations = member_stations(system, model, u, pattern_factors, n_stations=n_stations, include_member_loads=True, include_forces=True)

    factored_combinations: dict[str, dict] = {}
    governing_envelope: dict[str, dict] = {}
    for combo in model.combinations:
        combo_disp = {jid: [0.0] * 6 for jid in base_displacements}
        combo_react = {jid: [0.0] * 6 for jid in base_reactions}
        combo_forces = {fid: [0.0] * 6 for fid in base_forces}
        combo_stations = {
            fid: {
                key: (
                    list(values)
                    if key in ("xi", "x")
                    else [[0.0] * len(vector) for vector in values]
                    if key == "disp"
                    else [0.0] * len(values)
                )
                for key, values in station.items()
            }
            for fid, station in base_stations.items()
        }
        combo_area_stresses = {
            area_id: {key: 0.0 for key in stresses}
            for area_id, stresses in case_results[base_case_id]["area_stresses"].items()
        } if base_case_id in case_results else {}
        for case_id, factor in combo.factors.items():
            case = case_results.get(case_id)
            if not case:
                continue
            for jid, vals in case["displacements"].items():
                combo_disp[jid] = [combo_disp[jid][d] + factor * vals[d] for d in range(6)]
            for jid, vals in case["reactions"].items():
                combo_react[jid] = [combo_react[jid][d] + factor * vals[d] for d in range(6)]
            for fid, vals in case["member_forces"].items():
                combo_forces[fid] = [combo_forces[fid][d] + factor * vals[d] for d in range(6)]
            for fid, st in case["member_stations"].items():
                for key, vals in st.items():
                    if key in ("xi", "x"):
                        continue
                    current = combo_stations[fid][key]
                    if key == "disp":
                        combo_stations[fid][key] = [
                            [current[k][axis] + factor * vals[k][axis] for axis in range(3)]
                            for k in range(len(vals))
                        ]
                    else:
                        combo_stations[fid][key] = [
                            current[k] + factor * vals[k]
                            for k in range(len(vals))
                        ]
            for area_id, stresses in case.get("area_stresses", {}).items():
                combo_area_stresses.setdefault(area_id, {})
                for key, value in stresses.items():
                    combo_area_stresses[area_id][key] = combo_area_stresses[area_id].get(key, 0.0) + factor * value
        factored_combinations[combo.id] = {
            "displacements": combo_disp,
            "reactions": combo_react,
            "member_forces": combo_forces,
            "member_stations": combo_stations,
            "area_stresses": combo_area_stresses,
        }

    for fid in base_stations:
        envelope = {"max_abs_moment": 0.0, "max_abs_shear": 0.0, "max_tension": 0.0, "max_compression": 0.0, "governing_combo_id": ""}
        for combo_id, combo in factored_combinations.items():
            st = combo["member_stations"].get(fid)
            if not st:
                continue
            m = max((abs(v) for v in st.get("M2", []) + st.get("M3", [])), default=0.0)
            v = max((abs(x) for x in st.get("V2", []) + st.get("V3", [])), default=0.0)
            pvals = st.get("P", [])
            tension = max((x for x in pvals if x > 0), default=0.0)
            compression = max((-x for x in pvals if x < 0), default=0.0)
            if m > envelope["max_abs_moment"]:
                envelope["max_abs_moment"] = m
                envelope["governing_combo_id"] = combo_id
            envelope["max_abs_shear"] = max(envelope["max_abs_shear"], v)
            envelope["max_tension"] = max(envelope["max_tension"], tension)
            envelope["max_compression"] = max(envelope["max_compression"], compression)
        governing_envelope[fid] = envelope
    max_joint: str | None = None
    max_disp = 0.0
    displacements = base_displacements
    _, base_pattern_factors = first_static_case(model)
    base_system = assemble_system(model, base_pattern_factors)
    base_u = solve_displacements(base_system)
    area_stresses = area_stress_centroids(base_system, model, base_u)
    for jid, dvec in displacements.items():
        mag = float(np.linalg.norm(dvec[:3]))
        if max_joint is None or mag > max_disp:
            max_disp = mag
            max_joint = jid

    return LinearStaticDetailedResult(
        load_case_id=base_case_id,
        displacements=base_displacements,
        reactions=base_reactions,
        member_forces=base_forces,
        member_stations=base_stations,
        max_displacement_m=max_disp,
        max_displacement_joint=max_joint,
        case_results=case_results,
        combinations=factored_combinations,
        governing_envelope=governing_envelope,
        story_drifts=_story_drifts(model, displacements),
        area_stresses=area_stresses,
        model_hash=compute_model_hash(model),
        solver_version=SOLVER_VERSION,
        units="SI",
        equilibrium_residual=base_residual,
        timestamp_utc=utc_timestamp_now(),
    )


def modal_analysis(model: StructuralModel) -> tuple[list[float], list[float], list[float]]:
    system = assemble_system(model)
    frequencies, periods, participation, _ = solve_modal(system)
    if not frequencies:
        return [1.0], [1.0], [100.0]
    return frequencies, periods, participation


def modal_analysis_detailed(model: StructuralModel, max_modes: int = 6) -> dict:
    if not model.joints or (not model.frames and not model.areas):
        return {
            "frequencies": [],
            "periods": [],
            "participation_ratios": [],
            "mode_shapes": [],
            "member_mode_shapes": [],
            "max_eigenpair_residual": 0.0,
            "max_orthogonality_error": 0.0,
            "mass_formulation": "lumped",
            "model_hash": compute_model_hash(model),
        }
    system = assemble_system(model)
    frequencies, periods, participation, shapes = solve_modal(system, max_modes=max_modes)
    if not frequencies:
        return {
            "frequencies": [],
            "periods": [],
            "participation_ratios": [],
            "mode_shapes": [],
            "member_mode_shapes": [],
            "max_eigenpair_residual": 0.0,
            "max_orthogonality_error": 0.0,
            "mass_formulation": "lumped",
            "model_hash": compute_model_hash(model),
        }

    mode_shapes_by_joint: list[dict[str, list[float]]] = []
    member_mode_shapes: list[dict[str, list[list[float]]]] = []
    for raw_shape in shapes:
        u_vec = np.array(raw_shape, dtype=float)
        mode_shapes_by_joint.append({
            joint_id: u_vec[idx * 6 : idx * 6 + 6].tolist()
            for joint_id, idx in system.joint_index.items()
        })
        st = member_stations(
            system,
            model,
            u_vec,
            pattern_factors=None,
            n_stations=11,
            include_member_loads=False,
            include_forces=False,
        )
        member_mode_shapes.append({fid: entry["disp"] for fid, entry in st.items()})

    diagnostics = modal_diagnostics(system, frequencies, shapes)
    return {
        "frequencies": frequencies,
        "periods": periods,
        "participation_ratios": participation,
        "mode_shapes": mode_shapes_by_joint,
        "member_mode_shapes": member_mode_shapes,
        **diagnostics,
        "model_hash": compute_model_hash(model),
    }


def design_spectrum_sa(period: float, sds: float, sd1: float, tl: float = 8.0) -> float:
    """ASCE 7-16 §11.4.6 / SNI 1726:2019 design spectral acceleration Sa (in g)."""
    if sds <= 0.0:
        return 0.0
    t = max(0.0, float(period))
    ts = sd1 / sds if sd1 > 0.0 else 0.0
    t0 = 0.2 * ts
    if t < t0 and t0 > 0.0:
        return float(sds * (0.4 + 0.6 * (t / t0)))
    if t <= ts:
        return float(sds)
    if t <= tl:
        return float(sd1 / t) if t > 0.0 else float(sds)
    return float(sd1 * tl / (t * t)) if t > 0.0 else float(sds)


def _cqc_rho(period_i: float, period_j: float, damping_ratio: float) -> float:
    if period_i <= 0 or period_j <= 0:
        return 1.0 if period_i == period_j else 0.0
    omega_i = 2.0 * np.pi / period_i
    omega_j = 2.0 * np.pi / period_j
    beta = omega_j / omega_i
    xi = max(0.0, float(damping_ratio))
    denom = (1.0 - beta * beta) ** 2 + 4.0 * xi * xi * beta
    if denom <= 0:
        return 1.0
    return float(
        8.0 * xi * xi * beta ** 1.5 / denom
    )


def response_spectrum(
    model: StructuralModel,
    response_spectrum_vals: list[float],
    combination_method: str = "SRSS",
    damping_ratio: float = 0.05,
) -> SpectrumResult:
    frequencies, periods, participation = modal_analysis(model)
    pseudo_accelerations = [
        float(response_spectrum_vals[min(index, len(response_spectrum_vals) - 1)]) if response_spectrum_vals else 0.0
        for index in range(len(periods))
    ]
    system = assemble_system(model)
    total_mass = float(system.mass.diagonal()[::6].sum())
    modal_shears = [
        (part / 100.0) * total_mass * sa * 9.80665
        for part, sa in zip(participation, pseudo_accelerations)
    ]
    method = "CQC" if combination_method.upper() == "CQC" else "SRSS"
    if method == "SRSS" or len(modal_shears) < 2:
        combined = float(np.sqrt(sum(v * v for v in modal_shears))) if modal_shears else 0.0
    else:
        cqc_sum = 0.0
        for i, vi in enumerate(modal_shears):
            for j, vj in enumerate(modal_shears):
                rho = _cqc_rho(periods[i], periods[j], damping_ratio)
                cqc_sum += vi * vj * rho
        combined = float(max(0.0, cqc_sum) ** 0.5)
    return SpectrumResult(
        periods=periods,
        frequencies=frequencies,
        participation_ratios=participation,
        pseudo_accelerations=pseudo_accelerations,
        srss_base_shear=combined if method == "SRSS" else combined,
        base_shear=combined,
        combination_method=method,
        damping_ratio=max(0.0, float(damping_ratio)),
    )

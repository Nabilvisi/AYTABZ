from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict

from sap_cloud_shared import StructuralModel

from .fea_kernel import (
    assemble_system,
    compute_member_forces,
    solve_displacements,
    solve_modal,
)


class LinearStaticResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    displacements: dict[str, list[float]]
    reactions: dict[str, list[float]]
    member_forces: dict[str, list[float]]
    combinations: dict[str, dict[str, list[float]]] = {}


class SpectrumResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    periods: list[float]
    frequencies: list[float]
    participation_ratios: list[float]
    pseudo_accelerations: list[float]
    srss_base_shear: float = 0.0


def _solve_case(
    model: StructuralModel,
    pattern_factors: dict[str, float] | None = None,
) -> tuple[dict[str, list[float]], dict[str, list[float]], dict[str, list[float]]]:
    system = assemble_system(model, pattern_factors)
    u = solve_displacements(system)
    reactions = system.stiffness @ u - system.force
    displacements_by_joint = {
        joint_id: u[idx * 6 : idx * 6 + 6].tolist()
        for joint_id, idx in system.joint_index.items()
    }
    reactions_by_joint = {
        joint_id: reactions[idx * 6 : idx * 6 + 6].tolist()
        for joint_id, idx in system.joint_index.items()
    }
    member_forces = compute_member_forces(system, model, u)
    return displacements_by_joint, reactions_by_joint, member_forces


def linear_static(model: StructuralModel) -> LinearStaticResult:
    if not model.load_cases:
        displacements, reactions, member_forces = _solve_case(model, None)
        return LinearStaticResult(
            displacements=displacements,
            reactions=reactions,
            member_forces=member_forces,
            combinations={},
        )

    case_results: dict[str, tuple[dict[str, list[float]], dict[str, list[float]], dict[str, list[float]]]] = {}
    for load_case in model.load_cases:
        if load_case.type == "linear_static":
            case_results[load_case.id] = _solve_case(model, load_case.load_patterns)

    if not case_results:
        displacements, reactions, member_forces = _solve_case(model, None)
        return LinearStaticResult(
            displacements=displacements,
            reactions=reactions,
            member_forces=member_forces,
            combinations={},
        )

    first_case_id = next(iter(case_results))
    base_disp, base_react, base_forces = case_results[first_case_id]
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
    )


def modal_analysis(model: StructuralModel) -> tuple[list[float], list[float], list[float]]:
    system = assemble_system(model)
    frequencies, periods, participation, _ = solve_modal(system)
    if not frequencies:
        return [1.0], [1.0], [100.0]
    return frequencies, periods, participation


def response_spectrum(model: StructuralModel, response_spectrum_vals: list[float]) -> SpectrumResult:
    frequencies, periods, participation = modal_analysis(model)
    pseudo_accelerations = [
        float(response_spectrum_vals[min(index, len(response_spectrum_vals) - 1)]) if response_spectrum_vals else 0.0
        for index in range(len(periods))
    ]
    system = assemble_system(model)
    total_mass = float(sum(system.mass[idx * 6, idx * 6] for idx in range(len(system.joint_ids))))
    modal_shears = [
        (part / 100.0) * total_mass * sa * 9.80665
        for part, sa in zip(participation, pseudo_accelerations)
    ]
    srss = float(np.sqrt(sum(v * v for v in modal_shears))) if modal_shears else 0.0
    return SpectrumResult(
        periods=periods,
        frequencies=frequencies,
        participation_ratios=participation,
        pseudo_accelerations=pseudo_accelerations,
        srss_base_shear=srss,
    )

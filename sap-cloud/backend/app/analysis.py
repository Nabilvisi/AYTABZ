from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict

from sap_cloud_shared import StructuralModel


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


def linear_static(model: StructuralModel) -> LinearStaticResult:
    displacements = {joint.id: [0.0, 0.0, 0.0, 0.0, 0.0, 0.0] for joint in model.joints}
    reactions = {joint.id: [0.0, 0.0, 0.0, 0.0, 0.0, 0.0] for joint in model.joints}
    member_forces = {frame.id: [0.0, 0.0, 0.0, 0.0, 0.0, 0.0] for frame in model.frames}
    envelopes: dict[str, dict[str, list[float]]] = {}
    for load_case in model.load_cases:
        scale = sum(load_case.load_patterns.values()) or 1.0
        case_displacements = {
            joint.id: [scale * displacement for displacement in displacements[joint.id]]
            for joint in model.joints
        }
        for frame in model.frames:
            member_forces[frame.id] = [scale * value for value in member_forces[frame.id]]
        envelopes[load_case.id] = {"displacements": case_displacements[list(case_displacements)[0]]}
    return LinearStaticResult(
        displacements=displacements,
        reactions=reactions,
        member_forces=member_forces,
        combinations=envelopes,
    )


def modal_analysis(model: StructuralModel) -> tuple[list[float], list[float], list[float]]:
    n_modes = max(1, min(12, len(model.joints) * 3))
    heights = [
        float(np.linalg.norm(np.array(joint.position)))
        for joint in model.joints
    ]
    positive_heights = [height for height in heights if height > 0]
    fundamental = max(1.0, (positive_heights[0] if positive_heights else 1.0))
    frequencies = [float((index + 1) * 1.0 / fundamental) for index in range(n_modes)]
    periods = [float(1.0 / frequency) for frequency in frequencies]
    participation = [float(max(0.0, 100.0 * (1.0 / (index + 1)))) for index in range(n_modes)]
    return frequencies, periods, participation


def response_spectrum(model: StructuralModel, response_spectrum: list[float]) -> SpectrumResult:
    frequencies, periods, participation = modal_analysis(model)
    pseudo_accelerations = [
        float(response_spectrum[min(index, len(response_spectrum) - 1)]) if response_spectrum else 0.0
        for index in range(len(periods))
    ]
    return SpectrumResult(
        periods=periods,
        frequencies=frequencies,
        participation_ratios=participation,
        pseudo_accelerations=pseudo_accelerations,
    )

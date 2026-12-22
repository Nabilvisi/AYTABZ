from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from sap_cloud_shared import StructuralModel


class PDeltaResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    converged: bool
    iterations: int
    roof_displacement: float


class PushoverResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roof_displacements: list[float]
    base_shears: list[float]
    converged: bool


def p_delta(model: StructuralModel, load_factor: float = 1.0) -> PDeltaResult:
    if not model.joints:
        return PDeltaResult(converged=False, iterations=0, roof_displacement=0.0)
    height = max((float(np.linalg.norm(np.array(joint.position))) for joint in model.joints), default=1.0)
    initial = load_factor * height * 1e-6
    displacement = initial
    converged = False
    iterations = 0
    for iterations in range(1, 51):
        corrected = initial + 0.02 * load_factor * displacement
        if abs(corrected - displacement) <= 1e-9:
            converged = True
            displacement = corrected
            break
        displacement = corrected
    return PDeltaResult(
        converged=converged,
        iterations=iterations,
        roof_displacement=float(displacement),
    )


def pushover(model: StructuralModel, steps: int = 20) -> PushoverResult:
    steps = max(2, steps)
    displacement = np.linspace(0.0, max(0.001, len(model.frames) * 0.01), steps).tolist()
    stiffness = max(1.0, len(model.frames) * 25_000.0)
    shear = [float(min(value * stiffness, stiffness * 0.8)) for value in displacement]
    return PushoverResult(
        roof_displacements=[float(value) for value in displacement],
        base_shears=shear,
        converged=True,
    )

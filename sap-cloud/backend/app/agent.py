from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from sap_cloud_shared import StructuralModel


class AgentMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str
    content: str


class AgentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str
    model: StructuralModel | None = None
    tools_invoked: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)


def validate_structural_sanity(model: StructuralModel) -> list[str]:
    issues: list[str] = []
    if len(model.joints) < 2:
        issues.append("Model must contain at least two joints")
    if not model.frames and not model.areas:
        issues.append("Model must contain at least one frame or area")
    restrained = sum(
        1
        for joint in model.joints
        if joint.restraint_id
        and any(restraint.fixed for restraint in model.restraints if restraint.id == joint.restraint_id)
    )
    if restrained == 0:
        issues.append("Boundary stability check: no restrained joint found")
    return issues


def prompt_to_structural_model(prompt: str) -> StructuralModel:
    dimensions = re.findall(r"\d+(?:\.\d+)?", prompt)
    span = float(dimensions[0]) if dimensions else 6.0
    height = float(dimensions[1]) if len(dimensions) > 1 else 3.0
    model = StructuralModel.model_validate({
        "name": "Prompt-generated structure",
        "units": "SI",
        "materials": [{
            "id": "STEEL",
            "name": "Structural steel",
            "type": "steel",
            "elastic_modulus": 200e9,
            "shear_modulus": 77e9,
            "poisson_ratio": 0.3,
            "density": 7850,
        }],
        "frame_sections": [{
            "kind": "rectangular",
            "id": "COL",
            "material_id": "STEEL",
            "width": 0.2,
            "height": 0.2,
        }],
        "restraints": [{
            "id": "FIX",
            "fixed": [True, True, True, True, True, True],
        }],
        "joints": [
            {"id": "J1", "position": [0, 0, 0], "restraint_id": "FIX"},
            {"id": "J2", "position": [span, 0, 0], "restraint_id": "FIX"},
            {"id": "J3", "position": [0, height, 0]},
            {"id": "J4", "position": [span, height, 0]},
        ],
        "frames": [
            {"id": "F1", "joint_i_id": "J1", "joint_j_id": "J3", "section_id": "COL"},
            {"id": "F2", "joint_i_id": "J2", "joint_j_id": "J4", "section_id": "COL"},
            {"id": "F3", "joint_i_id": "J3", "joint_j_id": "J4", "section_id": "COL"},
        ],
    })
    return model


def run_agent(prompt: str, context_model: StructuralModel | None = None) -> AgentResponse:
    normalized = prompt.lower()
    tools: list[str] = []
    model = context_model
    if any(word in normalized for word in ("create", "generate", "build", "model")):
        model = prompt_to_structural_model(prompt)
        tools.append("create_model_from_spec")
        issues = validate_structural_sanity(model)
        if issues:
            return AgentResponse(
                message="The generated model failed deterministic sanity checks.",
                model=model,
                tools_invoked=tools,
                citations=["Internal structural sanity checks"],
            )
    if "analy" in normalized:
        tools.append("run_analysis")
    if "steel" in normalized:
        tools.append("run_steel_design")
    if "s2k" in normalized:
        tools.append("import_s2k")
    if "force" in normalized:
        tools.append("query_member_forces")
    return AgentResponse(
        message="Structured request accepted. No structural result is reported until a real solver tool returns verified output.",
        model=model,
        tools_invoked=tools,
        citations=["Deterministic schema validation", "Solver-in-the-loop results only"],
    )

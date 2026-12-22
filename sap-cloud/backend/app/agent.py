from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from sap_cloud_shared import StructuralModel

from .analysis import linear_static, modal_analysis
from .design import check_steel_member, optimize_steel_section
from .s2k import parse_s2k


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
    analysis_summary: dict[str, Any] | None = None
    design_checks: list[dict[str, Any]] = Field(default_factory=list)
    provider_used: str = "deterministic"


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    api_key: str
    model: str
    base_url: str


def resolve_llm_config() -> LLMConfig | None:
    provider = os.getenv("SAP_LLM_PROVIDER", "").strip().lower()
    api_key = os.getenv("SAP_LLM_API_KEY", "").strip()

    if not provider:
        if os.getenv("OPENAI_API_KEY"):
            provider = "openai"
            api_key = api_key or os.environ["OPENAI_API_KEY"].strip()
        elif os.getenv("GEMINI_API_KEY"):
            provider = "gemini"
            api_key = api_key or os.environ["GEMINI_API_KEY"].strip()
        elif os.getenv("ANTHROPIC_API_KEY"):
            provider = "anthropic"
            api_key = api_key or os.environ["ANTHROPIC_API_KEY"].strip()
        elif os.getenv("OPENROUTER_API_KEY"):
            provider = "openrouter"
            api_key = api_key or os.environ["OPENROUTER_API_KEY"].strip()

    if not provider or not api_key:
        return None

    default_models = {
        "openai": "gpt-4o-mini",
        "gemini": "gemini-2.5-flash",
        "anthropic": "claude-3-5-sonnet-latest",
        "openrouter": "openai/gpt-4o-mini",
    }
    default_urls = {
        "openai": "https://api.openai.com/v1/chat/completions",
        "openrouter": "https://openrouter.ai/api/v1/chat/completions",
        "gemini": "https://generativelanguage.googleapis.com/v1beta/models",
        "anthropic": "https://api.anthropic.com/v1/messages",
    }
    return LLMConfig(
        provider=provider,
        api_key=api_key,
        model=os.getenv("SAP_LLM_MODEL", default_models.get(provider, "gpt-4o-mini")).strip(),
        base_url=os.getenv("SAP_LLM_BASE_URL", default_urls.get(provider, "")).strip(),
    )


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
    dimensions = [float(val) for val in re.findall(r"\d+(?:\.\d+)?", prompt)]
    span = dimensions[0] if dimensions else 6.0
    height = dimensions[1] if len(dimensions) > 1 else 3.5
    return StructuralModel.model_validate({
        "name": "Prompt-generated portal frame",
        "units": "SI",
        "materials": [{
            "id": "STEEL",
            "name": "ASTM A992 Steel",
            "type": "steel",
            "elastic_modulus": 200e9,
            "shear_modulus": 77e9,
            "poisson_ratio": 0.3,
            "density": 7850,
        }],
        "frame_sections": [{
            "kind": "w_shape",
            "id": "W12X40",
            "material_id": "STEEL",
            "designation": "W12X40",
        }],
        "restraints": [{
            "id": "FIX",
            "fixed": [True, True, True, True, True, True],
        }],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [span, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J3", "position": [0.0, 0.0, height]},
            {"id": "J4", "position": [span, 0.0, height]},
        ],
        "frames": [
            {"id": "C1", "joint_i_id": "J1", "joint_j_id": "J3", "section_id": "W12X40"},
            {"id": "C2", "joint_i_id": "J2", "joint_j_id": "J4", "section_id": "W12X40"},
            {"id": "B1", "joint_i_id": "J3", "joint_j_id": "J4", "section_id": "W12X40"},
        ],
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD", "self_weight_multiplier": 1.0}],
        "load_cases": [{"id": "LC1", "name": "Dead", "type": "linear_static", "load_patterns": {"DL": 1.0}}],
        "frame_loads": [{
            "id": "FL1",
            "frame_id": "B1",
            "pattern_id": "DL",
            "type": "distributed",
            "direction": "V3",
            "relative_positions": [0.0, 1.0],
            "values": [-15_000.0],
        }],
    })


def _call_external_llm(config: LLMConfig, prompt: str, context_summary: str) -> dict[str, Any] | None:
    system_prompt = (
        "You are a structural engineering AI planner. Return strict JSON with keys: "
        "`actions` (list from ['create_model', 'run_analysis', 'run_steel_design', 'optimize_sections', 'query_forces']), "
        "`model_spec` (optional StructuralModel JSON matching SI units), and `explanation` (string). "
        "NEVER fabricate numerical structural forces or D/C ratios; leave results to solver tools."
    )
    user_content = f"Request: {prompt}\nContext: {context_summary}"

    try:
        with httpx.Client(timeout=20.0) as client:
            if config.provider in ("openai", "openrouter"):
                resp = client.post(
                    config.base_url,
                    headers={"Authorization": f"Bearer {config.api_key}", "Content-Type": "application/json"},
                    json={
                        "model": config.model,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_content},
                        ],
                    },
                )
                resp.raise_for_status()
                raw = resp.json()["choices"][0]["message"]["content"]
                return json.loads(raw)

            if config.provider == "gemini":
                url = f"{config.base_url.rstrip('/')}/{config.model}:generateContent?key={config.api_key}"
                resp = client.post(
                    url,
                    json={
                        "contents": [{"parts": [{"text": f"{system_prompt}\n\n{user_content}"}]}],
                        "generationConfig": {"responseMimeType": "application/json"},
                    },
                )
                resp.raise_for_status()
                raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                return json.loads(raw)

            if config.provider == "anthropic":
                resp = client.post(
                    config.base_url,
                    headers={
                        "x-api-key": config.api_key,
                        "anthropic-version": "2023-06-01",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": config.model,
                        "max_tokens": 1500,
                        "system": system_prompt,
                        "messages": [{"role": "user", "content": user_content}],
                    },
                )
                resp.raise_for_status()
                raw = resp.json()["content"][0]["text"]
                return json.loads(raw)
    except Exception:
        return None
    return None


def run_agent(
    prompt: str,
    context_model: StructuralModel | None = None,
    selected_member_id: str | None = None,
) -> AgentResponse:
    normalized = prompt.lower()
    tools: list[str] = []
    citations = ["Deterministic schema validation", "Solver-in-the-loop results only"]
    model = context_model
    provider_used = "deterministic"

    llm_cfg = resolve_llm_config()
    llm_plan: dict[str, Any] | None = None
    if llm_cfg is not None:
        ctx = (
            f"Current model '{model.name}' ({len(model.joints)} joints, {len(model.frames)} frames). "
            f"Selected member: {selected_member_id or 'none'}."
            if model
            else "No model loaded yet."
        )
        llm_plan = _call_external_llm(llm_cfg, prompt, ctx)
        if llm_plan is not None:
            provider_used = f"{llm_cfg.provider}:{llm_cfg.model}"
            if isinstance(llm_plan.get("model_spec"), dict):
                try:
                    model = StructuralModel.model_validate(llm_plan["model_spec"])
                    tools.append("create_model_from_spec")
                except Exception:
                    pass

    actions = set(llm_plan.get("actions", [])) if llm_plan else set()
    if "s2k" in normalized and "table:" in normalized:
        model = parse_s2k(prompt)
        tools.append("import_s2k")
    elif model is None or any(word in normalized for word in ("create", "generate", "build", "model")) or "create_model" in actions:
        if "create_model_from_spec" not in tools:
            model = prompt_to_structural_model(prompt)
            tools.append("create_model_from_spec")

    if model is not None:
        issues = validate_structural_sanity(model)
        if issues:
            return AgentResponse(
                message="The structural model failed deterministic sanity checks: " + "; ".join(issues),
                model=model,
                tools_invoked=tools,
                citations=citations + ["Internal structural sanity checks"],
                provider_used=provider_used,
            )

    analysis_summary: dict[str, Any] | None = None
    design_checks: list[dict[str, Any]] = []
    static_res = None

    need_analysis = (
        any(word in normalized for word in ("analy", "solve", "force", "displacement", "modal", "check", "design", "optim"))
        or bool(actions & {"run_analysis", "run_steel_design", "optimize_sections", "query_forces"})
    )

    if model is not None and need_analysis:
        static_res = linear_static(model)
        frequencies, periods, _ = modal_analysis(model)
        tools.append("run_analysis")
        max_disp = max(
            (sum(v * v for v in disp[:3]) ** 0.5 for disp in static_res.displacements.values()),
            default=0.0,
        )
        analysis_summary = {
            "max_displacement_m": max_disp,
            "fundamental_frequency_hz": frequencies[0] if frequencies else 0.0,
            "fundamental_period_s": periods[0] if periods else 0.0,
            "member_forces": static_res.member_forces,
        }
        citations.append("6-DOF Direct Stiffness Solver & Generalized Eigenvalue Modal Analysis")

        if any(word in normalized for word in ("force",)) or "query_forces" in actions:
            tools.append("query_member_forces")

        if any(word in normalized for word in ("steel", "aisc", "design", "optim")) or bool(
            actions & {"run_steel_design", "optimize_sections"}
        ):
            tools.append("run_steel_design")
            for frame in model.frames:
                forces = static_res.member_forces.get(frame.id, [0.0] * 6)
                axial = forces[0]
                moment = max(abs(forces[4]), abs(forces[5]))
                sec = next((s for s in model.frame_sections if s.id == frame.section_id), None)
                designation = getattr(sec, "designation", "W12X40")
                if designation.upper() not in ("W8X24", "W10X33", "W12X40"):
                    designation = "W12X40"
                check = check_steel_member(frame.id, axial, moment, designation=designation)
                design_checks.append(check.model_dump())

            if any(word in normalized for word in ("optim", "upsize", "resize")) or "optimize_sections" in actions:
                tools.append("optimize_failing_sections")
                for check in design_checks:
                    if check["status"] == "FAIL":
                        check["recommended_section"] = optimize_steel_section(
                            check["axial_demand"], check["moment_demand"]
                        )
            citations.append("AISC 360 Steel Interaction Check")

    parts: list[str] = []
    if llm_plan and isinstance(llm_plan.get("explanation"), str):
        parts.append(llm_plan["explanation"])
    elif model is not None:
        parts.append(f"Model '{model.name}' validated ({len(model.joints)} joints, {len(model.frames)} frames).")

    if analysis_summary is not None:
        parts.append(
            f"Verified 6-DOF solver output: max displacement = {analysis_summary['max_displacement_m']:.6e} m, "
            f"f1 = {analysis_summary['fundamental_frequency_hz']:.3f} Hz (T1 = {analysis_summary['fundamental_period_s']:.4f} s)."
        )
        if selected_member_id and selected_member_id in analysis_summary["member_forces"]:
            f_sel = analysis_summary["member_forces"][selected_member_id]
            parts.append(
                f"Member {selected_member_id} forces [P, V2, V3, T, M2, M3]: {[round(x, 2) for x in f_sel]}."
            )
    elif not parts:
        parts.append("Structured request accepted. No structural result is reported until a real solver tool returns verified output.")

    return AgentResponse(
        message=" ".join(parts),
        model=model,
        tools_invoked=tools,
        citations=citations,
        analysis_summary=analysis_summary,
        design_checks=design_checks,
        provider_used=provider_used,
    )

import asyncio
import os

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from sap_cloud_shared import StructuralModel

from .auth import AuthContext, AuthError, authenticate_request
from .bim_exchange import export_ifc, parse_ifc
from .fea_kernel import compute_model_hash
from .governance import AI_TOOL_REGISTRY, GovernanceStore, detect_prompt_injection, problem_response
from .sni_design import (
    CODE_REGISTRY,
    eurocode2_concrete_beam,
    eurocode3_steel_check,
    optimize_sni_steel_section,
    sni_1726_seismic_elf,
    sni_1729_steel_interaction,
    sni_2847_concrete_beam,
    sni_2847_concrete_column,
    sni_7860_seismic_steel_check,
    sni_7972_steel_connection,
)
from .worker_sandbox import run_sandboxed_solver

from .s2k import parse_s2k, serialize_s2k
from .solver import AnalysisRequest, SolverJobRunner
from .agent import AgentMessage, AgentResponse, run_agent
from .analysis import (
    design_spectrum_sa,
    linear_static,
    linear_static_detailed,
    modal_analysis as run_modal_tuples,
    modal_analysis_detailed,
    response_spectrum,
)
from .fiber_section import (
    build_rc_beam_fibers,
    build_rectangular_steel_fibers,
    build_w_shape_fibers,
    fiber_moment_curvature,
)
from .nonlinear import (
    corotational_cantilever_analysis,
    corotational_frame_analysis,
    euler_buckling_factor,
    nonlinear_frame_pushover,
    p_delta,
    pushover,
)
from .dynamics import hht_alpha_model, linear_time_history
from .frequency import psd_analysis, steady_state_frf
from .opensees_adapter import OpenSeesAdapter
from .design import (
    check_steel_member,
    design_concrete_column,
    design_reinforced_concrete,
    optimize_steel_section,
)


class AgentRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1)
    model: dict | None = None
    selected_member_id: str | None = None
    history: list[AgentMessage] = Field(default_factory=list)


def _validate_model(raw: dict) -> StructuralModel:
    try:
        return StructuralModel.model_validate(raw)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _parse_allowed_origins() -> list[str]:
    raw = os.getenv(
        "ALLOWED_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000",
    )
    origins = [origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip()]
    return origins or ["http://localhost:3000", "http://127.0.0.1:3000"]


app = FastAPI(
    title="SAP Cloud API",
    version="0.1.0",
    description="Clean-room structural analysis and design API.",
)

allowed_origins = _parse_allowed_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials="*" not in allowed_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

jobs = SolverJobRunner()


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/analysis/jobs")
async def submit_analysis(request: AnalysisRequest, backend: str = "direct_stiffness") -> dict[str, str]:
    job_id = await jobs.submit(request, backend)
    return {"job_id": job_id}


@app.get("/analysis/jobs/{job_id}")
async def analysis_status(job_id: str) -> dict:
    try:
        return jobs.status(job_id).model_dump()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Analysis job not found") from exc


@app.get("/analysis/jobs/{job_id}/result")
async def analysis_result(job_id: str) -> dict:
    try:
        return jobs.result(job_id).model_dump()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Analysis job not found") from exc


@app.get("/analysis/jobs/{job_id}/stream")
async def analysis_stream(job_id: str) -> StreamingResponse:
    try:
        async def event_stream():
            async for event in jobs.stream(job_id):
                yield f"data: {event}\n\n"
        return StreamingResponse(event_stream(), media_type="text/event-stream")
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Analysis job not found") from exc


@app.post("/import/s2k")
async def import_s2k(text: dict[str, str]) -> dict:
    return parse_s2k(text["text"]).model_dump()


@app.post("/export/s2k")
async def export_s2k(payload: dict) -> dict[str, str]:
    model = payload["model"]
    unit_system = payload.get("unit_system", "SI")
    parsed = _validate_model(model)
    try:
        return {"text": serialize_s2k(parsed, unit_system)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/import/ifc")
async def import_ifc_endpoint(payload: dict) -> dict:
    try:
        return parse_ifc(str(payload.get("text", ""))).model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/export/ifc")
async def export_ifc_endpoint(payload: dict) -> dict[str, str]:
    parsed = _validate_model(payload["model"])
    return {"text": export_ifc(parsed)}


@app.post("/agent/run")
async def agent_run(req: AgentRunRequest) -> dict:
    model = _validate_model(req.model) if req.model is not None else None
    return run_agent(
        req.prompt,
        model,
        selected_member_id=req.selected_member_id,
        history=req.history,
    ).model_dump()


@app.post("/analysis/linear-static")
async def linear_static_analysis(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    try:
        return linear_static_detailed(model).model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/analysis/modal")
async def modal_analysis(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    raw_max = int(payload.get("max_modes", 6))
    max_modes = min(12, max(1, raw_max))
    return modal_analysis_detailed(model, max_modes=max_modes)


@app.post("/analysis/spectrum")
async def spectrum_analysis(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    params = payload.get("parameters")
    if isinstance(params, dict):
        sds = float(params.get("sds", 0.0))
        sd1 = float(params.get("sd1", 0.0))
        tl = float(params.get("tl", 8.0))
        r = max(1e-6, float(params.get("r", 1.0)))
        ie = float(params.get("ie", 1.0))
        combination_method = str(params.get("combination_method", "SRSS")).upper()
        damping_ratio = float(params.get("damping_ratio", 0.05))
        _, periods, _ = run_modal_tuples(model)
        sa_list = [design_spectrum_sa(t, sds, sd1, tl) * (ie / r) for t in periods]
        result = response_spectrum(
            model,
            sa_list,
            combination_method=combination_method,
            damping_ratio=damping_ratio,
        ).model_dump()
        result["parameters"] = {
            "sds": sds,
            "sd1": sd1,
            "tl": tl,
            "r": r,
            "ie": ie,
            "combination_method": combination_method,
            "damping_ratio": damping_ratio,
        }
        return result
    result = response_spectrum(
        model,
        payload.get("spectrum", []),
        combination_method=str(payload.get("combination_method", "SRSS")),
        damping_ratio=float(payload.get("damping_ratio", 0.05)),
    )
    return result.model_dump()


@app.post("/analysis/pushover")
async def pushover_analysis(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    return pushover(model, payload.get("steps", 20)).model_dump()


@app.post("/analysis/p-delta")
async def p_delta_analysis(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    return p_delta(model, payload.get("load_factor", 1.0)).model_dump()


@app.post("/analysis/buckling")
async def buckling_analysis(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    try:
        return euler_buckling_factor(model, float(payload.get("load_factor", 1.0)))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/analysis/corotational")
async def corotational_analysis_endpoint(payload: dict) -> dict:
    try:
        return corotational_cantilever_analysis(
            length=float(payload["length"]),
            ea=float(payload["ea"]),
            ei=float(payload["ei"]),
            tip_load_y=float(payload["tip_load_y"]),
            n_elements=int(payload.get("n_elements", 10)),
            n_steps=int(payload.get("n_steps", 10)),
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/analysis/corotational-3d")
async def corotational_3d_analysis_endpoint(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    try:
        return corotational_frame_analysis(
            model,
            load_factor=float(payload.get("load_factor", 1.0)),
            n_steps=int(payload.get("n_steps", 10)),
            tol=float(payload.get("tol", 1e-7)),
            max_iter=int(payload.get("max_iter", 30)),
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/analysis/frame-pushover")
async def frame_pushover_endpoint(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    try:
        return nonlinear_frame_pushover(
            model,
            target_lateral_load=float(payload.get("target_lateral_load", 200_000.0)),
            steps=int(payload.get("steps", 20)),
            fy_pa=float(payload.get("fy_mpa", 345.0)) * 1e6,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/analysis/fiber-moment-curvature")
async def fiber_moment_curvature_endpoint(payload: dict) -> dict:
    try:
        kind = str(payload.get("kind", "w_shape"))
        if kind == "w_shape":
            fibers = build_w_shape_fibers(str(payload.get("designation", "W14X68")))
        elif kind == "rc_beam":
            fibers = build_rc_beam_fibers(
                width=float(payload["width_m"]),
                height=float(payload["depth_m"]),
                as_bot_m2=float(payload["as_bot_m2"]),
                d_bot_m=float(payload.get("d_bot_m", float(payload["depth_m"]) - 0.05)),
            )
        else:
            fibers = build_rectangular_steel_fibers(
                width=float(payload["width_m"]),
                height=float(payload["depth_m"]),
            )
        return fiber_moment_curvature(
            fibers,
            axial_load_n=float(payload.get("axial_load_n", 0.0)),
            max_curvature=float(payload.get("max_curvature", 0.06)),
            n_steps=int(payload.get("n_steps", 40)),
            fy_pa=float(payload.get("fy_mpa", 345.0)) * 1e6,
            fc_pa=float(payload.get("fc_mpa", 28.0)) * 1e6,
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/analysis/time-history")
async def time_history_analysis(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    try:
        return linear_time_history(
            model,
            dt=float(payload.get("dt", 0.01)),
            duration_s=float(payload.get("duration_s", 2.0)),
            damping_ratio=float(payload.get("damping_ratio", 0.05)),
            ground_accel=payload.get("ground_accel"),
            ground_direction=str(payload.get("ground_direction", "X")).upper(),  # type: ignore[arg-type]
            monitored_joint_id=payload.get("monitored_joint_id"),
            monitored_dof=payload.get("monitored_dof"),
            beta=float(payload.get("beta", 0.25)),
            gamma=float(payload.get("gamma", 0.50)),
        ).model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/analysis/hht-alpha")
async def hht_alpha_analysis(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    try:
        return hht_alpha_model(
            model,
            dt=float(payload.get("dt", 0.01)),
            duration_s=float(payload.get("duration_s", 2.0)),
            damping_ratio=float(payload.get("damping_ratio", 0.05)),
            alpha_os=float(payload["alpha_os"]) if payload.get("alpha_os") is not None else None,
            alpha_alt=float(payload["alpha_alt"]) if payload.get("alpha_alt") is not None else None,
            ground_accel=payload.get("ground_accel"),
            ground_direction=str(payload.get("ground_direction", "X")).upper(),  # type: ignore[arg-type]
            monitored_joint_id=payload.get("monitored_joint_id"),
            monitored_dof=payload.get("monitored_dof"),
        ).model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/analysis/steady-state")
async def steady_state_analysis(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    try:
        return steady_state_frf(
            model,
            freq_min_hz=float(payload.get("freq_min_hz", 0.2)),
            freq_max_hz=float(payload.get("freq_max_hz", 20.0)),
            n_points=int(payload.get("n_points", 100)),
            damping_ratio=float(payload.get("damping_ratio", 0.05)),
            force_joint_id=payload.get("force_joint_id"),
            force_dof=int(payload.get("force_dof", 0)),
            force_amplitude=float(payload.get("force_amplitude", 1000.0)),
        ).model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/analysis/psd")
async def psd_analysis_endpoint(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    try:
        return psd_analysis(
            model,
            freq_min_hz=float(payload.get("freq_min_hz", 0.2)),
            freq_max_hz=float(payload.get("freq_max_hz", 20.0)),
            n_points=int(payload.get("n_points", 120)),
            input_psd_value=float(payload.get("input_psd_value", 1.0)),
            damping_ratio=float(payload.get("damping_ratio", 0.05)),
            force_joint_id=payload.get("force_joint_id"),
            force_dof=int(payload.get("force_dof", 0)),
        ).model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/analysis/capabilities")
async def analysis_capabilities() -> dict:
    opensees = OpenSeesAdapter().capability_status()
    return {
        "linear_static": {"available": True, "engine": "direct-stiffness-sparse-v1"},
        "modal": {"available": True, "mass_formulation": "lumped"},
        "newmark_time_history": {"available": True, "engine": "newmark-sparse-v1"},
        "hht_alpha": {"available": True, "convention": "opensees_alpha_in_[2/3,1]"},
        "steady_state_frf": {"available": True, "engine": "frf-sparse-complex-v1"},
        "psd": {"available": True, "engine": "psd-frf-v1"},
        "nonlinear_static_pushover": {"available": True},
        "euler_buckling": {"available": True},
        "openseespy": opensees,
    }


@app.post("/design/steel")
async def steel_design(payload: dict) -> dict:
    try:
        return check_steel_member(
            payload["member_id"],
            payload["axial_demand"],
            payload["moment_demand"],
            payload.get("designation", "W12X40"),
            payload.get("fy_mpa", 345.0),
            payload.get("moment_demand_y", 0.0),
            payload.get("shear_demand", 0.0),
            payload.get("length_m"),
            payload.get("k_factor", 1.0),
            payload.get("lb_m"),
            payload.get("cb", 1.0),
        ).model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/design/concrete")
async def concrete_design(payload: dict) -> dict:
    try:
        return design_reinforced_concrete(
            payload["member_id"],
            payload["width"],
            payload["depth"],
            payload["factored_moment"],
            payload["factored_shear"],
            payload.get("fy_mpa", 420.0),
            payload.get("fc_mpa", 28.0),
        ).model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/design/concrete-column")
async def concrete_column_design(payload: dict) -> dict:
    try:
        return design_concrete_column(
            payload["member_id"],
            payload["width"],
            payload["depth"],
            payload["axial_demand"],
            payload["moment_demand"],
            payload.get("fy_mpa", 420.0),
            payload.get("fc_mpa", 28.0),
            payload.get("reinforcement_ratio", 0.02),
        ).model_dump()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Milestone M5 — Version-Pinned Indonesian SNI Design Modules
# ---------------------------------------------------------------------------

@app.get("/design/codes")
async def list_design_codes() -> dict:
    return {"codes": CODE_REGISTRY}


@app.post("/design/sni/seismic")
async def sni_seismic_endpoint(payload: dict) -> dict:
    try:
        return sni_1726_seismic_elf(
            story_weights_kn=[float(x) for x in payload["story_weights_kn"]],
            story_heights_m=[float(x) for x in payload["story_heights_m"]],
            sds=float(payload["sds"]),
            sd1=float(payload["sd1"]),
            r_factor=float(payload["r_factor"]),
            ie_factor=float(payload.get("ie_factor", 1.0)),
            ct=float(payload.get("ct", 0.0724)),
            x_exp=float(payload.get("x_exp", 0.8)),
            tl_s=float(payload.get("tl_s", 8.0)),
            t_override_s=float(payload["t_override_s"]) if payload.get("t_override_s") is not None else None,
            drift_limit=float(payload.get("drift_limit", 0.020)),
        ).model_dump()
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/design/sni/steel")
async def sni_steel_endpoint(payload: dict) -> dict:
    try:
        return sni_1729_steel_interaction(
            member_id=str(payload["member_id"]),
            load_combination=str(payload.get("load_combination", "LRFD")),
            pr_kn=float(payload["pr_kn"]) if payload.get("pr_kn") is not None else None,
            pc_kn=float(payload["pc_kn"]) if payload.get("pc_kn") is not None else None,
            mrx_knm=float(payload["mrx_knm"]) if payload.get("mrx_knm") is not None else None,
            mcx_knm=float(payload["mcx_knm"]) if payload.get("mcx_knm") is not None else None,
            mry_knm=float(payload.get("mry_knm", 0.0)),
            mcy_knm=float(payload.get("mcy_knm", 1.0)),
            vr_kn=float(payload.get("vr_kn", 0.0)),
            vc_kn=float(payload["vc_kn"]) if payload.get("vc_kn") is not None else None,
            designation=payload.get("designation"),
            axial_demand_n=float(payload.get("axial_demand_n", 0.0)),
            moment_demand_nm=float(payload.get("moment_demand_nm", 0.0)),
            moment_demand_y_nm=float(payload.get("moment_demand_y_nm", 0.0)),
            shear_demand_n=float(payload.get("shear_demand_n", 0.0)),
            fy_mpa=float(payload.get("fy_mpa", 345.0)),
            length_m=float(payload["length_m"]) if payload.get("length_m") is not None else None,
            k_factor=float(payload.get("k_factor", 1.0)),
            lb_m=float(payload["lb_m"]) if payload.get("lb_m") is not None else None,
            cb=float(payload.get("cb", 1.0)),
        ).model_dump()
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/design/sni/optimize")
async def sni_optimize_endpoint(payload: dict) -> dict:
    try:
        return optimize_sni_steel_section(
            axial_demand_n=float(payload["axial_demand_n"]),
            moment_demand_nm=float(payload["moment_demand_nm"]),
            shear_demand_n=float(payload.get("shear_demand_n", 0.0)),
            fy_mpa=float(payload.get("fy_mpa", 345.0)),
            length_m=float(payload["length_m"]) if payload.get("length_m") is not None else None,
            objective=str(payload.get("objective", "min_weight")),
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/design/sni/concrete-beam")
async def sni_concrete_beam_endpoint(payload: dict) -> dict:
    try:
        return sni_2847_concrete_beam(
            member_id=str(payload["member_id"]),
            width_m=float(payload["width_m"]),
            depth_m=float(payload["depth_m"]),
            factored_moment_knm=float(payload["factored_moment_knm"]),
            factored_shear_kn=float(payload["factored_shear_kn"]),
            fc_mpa=float(payload.get("fc_mpa", 28.0)),
            fy_mpa=float(payload.get("fy_mpa", 420.0)),
            cover_m=float(payload.get("cover_m", 0.04)),
            bar_diameter_mm=float(payload.get("bar_diameter_mm", 19.0)),
            load_combination=str(payload.get("load_combination", "1.2D+1.6L")),
        ).model_dump()
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/design/sni/concrete-column")
async def sni_concrete_column_endpoint(payload: dict) -> dict:
    try:
        return sni_2847_concrete_column(
            member_id=str(payload["member_id"]),
            width_m=float(payload["width_m"]),
            depth_m=float(payload["depth_m"]),
            axial_demand_kn=float(payload["axial_demand_kn"]),
            moment_demand_knm=float(payload["moment_demand_knm"]),
            fc_mpa=float(payload.get("fc_mpa", 28.0)),
            fy_mpa=float(payload.get("fy_mpa", 420.0)),
            reinforcement_ratio=float(payload.get("reinforcement_ratio", 0.02)),
            load_combination=str(payload.get("load_combination", "1.2D+1.6L")),
        ).model_dump()
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/design/sni/seismic-steel")
async def sni_seismic_steel_endpoint(payload: dict) -> dict:
    try:
        return sni_7860_seismic_steel_check(
            member_id=str(payload["member_id"]),
            designation=str(payload.get("designation", "W14X68")),
            ductility_class=str(payload.get("ductility_class", "SMF")),
            fy_mpa=float(payload.get("fy_mpa", 345.0)),
            ry_factor=float(payload.get("ry_factor", 1.1)),
            sum_mpc_knm=float(payload["sum_mpc_knm"]) if payload.get("sum_mpc_knm") is not None else None,
            sum_mpb_knm=float(payload["sum_mpb_knm"]) if payload.get("sum_mpb_knm") is not None else None,
            load_combination=str(payload.get("load_combination", "SEISMIC")),
        ).model_dump()
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/design/sni/connection")
async def sni_connection_endpoint(payload: dict) -> dict:
    try:
        return sni_7972_steel_connection(
            connection_id=str(payload["connection_id"]),
            shear_demand_kn=float(payload["shear_demand_kn"]),
            tension_demand_kn=float(payload.get("tension_demand_kn", 0.0)),
            n_bolts=int(payload.get("n_bolts", 4)),
            bolt_diameter_mm=float(payload.get("bolt_diameter_mm", 20.0)),
            fub_mpa=float(payload.get("fub_mpa", 825.0)),
            plate_thickness_mm=float(payload.get("plate_thickness_mm", 12.0)),
            plate_fu_mpa=float(payload.get("plate_fu_mpa", 400.0)),
        ).model_dump()
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/design/eurocode/steel")
async def eurocode_steel_endpoint(payload: dict) -> dict:
    try:
        return eurocode3_steel_check(
            member_id=str(payload["member_id"]),
            designation=str(payload.get("designation", "W12X40")),
            axial_demand_kn=float(payload.get("axial_demand_kn", 0.0)),
            moment_demand_knm=float(payload.get("moment_demand_knm", 0.0)),
            shear_demand_kn=float(payload.get("shear_demand_kn", 0.0)),
            fy_mpa=float(payload.get("fy_mpa", 355.0)),
        ).model_dump()
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/design/eurocode/concrete")
async def eurocode_concrete_endpoint(payload: dict) -> dict:
    try:
        return eurocode2_concrete_beam(
            member_id=str(payload["member_id"]),
            width_m=float(payload["width_m"]),
            depth_m=float(payload["depth_m"]),
            moment_demand_knm=float(payload["moment_demand_knm"]),
            shear_demand_kn=float(payload["shear_demand_kn"]),
            fck_mpa=float(payload.get("fck_mpa", 30.0)),
            fyk_mpa=float(payload.get("fyk_mpa", 500.0)),
            as_mm2=float(payload.get("as_mm2", 1200.0)),
        ).model_dump()
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Milestones M6 & M7 — Governance, Immutable Versions, RBAC, & OpenAPI v1 Jobs
# ---------------------------------------------------------------------------

_governance_store: GovernanceStore | None = None


def get_governance_store() -> GovernanceStore:
    global _governance_store
    if _governance_store is None:
        _governance_store = GovernanceStore()
    return _governance_store


def set_governance_store(store: GovernanceStore) -> None:
    global _governance_store
    _governance_store = store


def _execute_v1_job_sync(store: GovernanceStore, job_id: str, analysis_type: str, model: StructuralModel, options: dict) -> None:
    try:
        if not store.update_job(job_id, "ASSEMBLING", 25.0, "Dispatching to isolated worker sandbox"):
            return
        if not store.update_job(job_id, "SOLVING", 60.0, f"Executing {analysis_type} in sandboxed worker"):
            return
        res = run_sandboxed_solver(analysis_type, model.model_dump(mode="json"), options)
        store.update_job(job_id, "POST_PROCESSING", 90.0, "Recording result provenance")
        store.update_job(job_id, "COMPLETED", 100.0, "Analysis completed in sandbox", result=res)
    except Exception as exc:
        store.update_job(job_id, "FAILED", 100.0, "Analysis failed", error_detail=str(exc))


def _resolve_auth(
    request: Request,
    authorization: str | None,
    x_user_id: str,
    x_user_role: str,
    x_tenant_id: str,
) -> AuthContext | JSONResponse:
    try:
        return authenticate_request(
            authorization=authorization,
            x_user_id=x_user_id,
            x_user_role=x_user_role,
            x_tenant_id=x_tenant_id,
        )
    except AuthError as exc:
        resp = problem_response(401, "Unauthorized", str(exc), instance=str(request.url.path))
        resp.headers["WWW-Authenticate"] = "Bearer"
        return resp


@app.get("/v1/ai/tools")
async def list_ai_tools() -> dict:
    return {"tools": AI_TOOL_REGISTRY}


@app.post("/v1/models/{project_id}/versions", status_code=201)
async def commit_model_version_endpoint(
    project_id: str,
    payload: dict,
    request: Request,
    authorization: str | None = Header(default=None),
    x_user_id: str = Header(default="anonymous"),
    x_user_role: str = Header(default="modeler"),
    x_tenant_id: str = Header(default="default"),
):
    auth = _resolve_auth(request, authorization, x_user_id, x_user_role, x_tenant_id)
    if isinstance(auth, JSONResponse):
        return auth
    model = _validate_model(payload["model"])
    store = get_governance_store()
    record = store.commit_model_version(
        project_id=project_id,
        model_hash=compute_model_hash(model),
        model_dict=model.model_dump(mode="json"),
        author=auth.user_id,
        role=auth.role,
        source=str(payload.get("source", "api")),
        parent_version_id=payload.get("parent_version_id"),
        change_summary=str(payload.get("change_summary", "")),
        tenant_id=auth.tenant_id,
    )
    return record


@app.get("/v1/models/{project_id}/versions")
async def list_model_versions_endpoint(
    project_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
    x_user_id: str = Header(default="anonymous"),
    x_user_role: str = Header(default="modeler"),
    x_tenant_id: str = Header(default="default"),
):
    auth = _resolve_auth(request, authorization, x_user_id, x_user_role, x_tenant_id)
    if isinstance(auth, JSONResponse):
        return auth
    store = get_governance_store()
    return {"project_id": project_id, "tenant_id": auth.tenant_id, "versions": store.list_model_versions(project_id, tenant_id=auth.tenant_id)}


@app.get("/v1/models/versions/{version_id}")
async def get_model_version_endpoint(
    version_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
    x_user_id: str = Header(default="anonymous"),
    x_user_role: str = Header(default="modeler"),
    x_tenant_id: str = Header(default="default"),
):
    auth = _resolve_auth(request, authorization, x_user_id, x_user_role, x_tenant_id)
    if isinstance(auth, JSONResponse):
        return auth
    store = get_governance_store()
    try:
        rec = store.get_model_version(version_id, tenant_id=auth.tenant_id)
    except PermissionError as exc:
        return problem_response(403, "Cross-Tenant Access Denied", str(exc), instance=str(request.url.path))
    if rec is None:
        return problem_response(404, "Model Version Not Found", f"No model version with ID '{version_id}'.", instance=str(request.url.path))
    return rec


@app.post("/v1/analysis-jobs")
async def submit_v1_analysis_job(
    payload: dict,
    request: Request,
    idempotency_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_user_id: str = Header(default="anonymous"),
    x_user_role: str = Header(default="analyst"),
    x_tenant_id: str = Header(default="default"),
):
    auth = _resolve_auth(request, authorization, x_user_id, x_user_role, x_tenant_id)
    if isinstance(auth, JSONResponse):
        return auth
    model_raw = payload.get("model")
    if model_raw is None:
        return problem_response(422, "Missing Model", "Request payload must include 'model'.", instance=str(request.url.path))
    model = _validate_model(model_raw)
    analysis_type = str(payload.get("analysis_type", "linear_static"))
    options = payload.get("options") if isinstance(payload.get("options"), dict) else {}
    store = get_governance_store()
    job, created = store.create_analysis_job(
        analysis_type=analysis_type,
        model_dict=model.model_dump(mode="json"),
        actor_id=auth.user_id,
        actor_role=auth.role,
        model_version_id=payload.get("model_version_id"),
        idempotency_key=idempotency_key,
        tenant_id=auth.tenant_id,
    )
    if created:
        asyncio.create_task(asyncio.to_thread(_execute_v1_job_sync, store, job["job_id"], analysis_type, model, options))
    return JSONResponse(
        status_code=202,
        content=job,
        headers={"Location": f"/v1/analysis-jobs/{job['job_id']}"},
    )


@app.get("/v1/analysis-jobs/{job_id}")
async def get_v1_analysis_job(
    job_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
    x_user_id: str = Header(default="anonymous"),
    x_user_role: str = Header(default="analyst"),
    x_tenant_id: str = Header(default="default"),
):
    auth = _resolve_auth(request, authorization, x_user_id, x_user_role, x_tenant_id)
    if isinstance(auth, JSONResponse):
        return auth
    store = get_governance_store()
    try:
        job = store.get_job(job_id, include_result=False, tenant_id=auth.tenant_id)
    except PermissionError as exc:
        return problem_response(403, "Cross-Tenant Access Denied", str(exc), instance=str(request.url.path))
    if job is None:
        return problem_response(404, "Analysis Job Not Found", f"No analysis job with ID '{job_id}'.", instance=str(request.url.path))
    return job


@app.delete("/v1/analysis-jobs/{job_id}")
async def cancel_v1_analysis_job(
    job_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
    x_user_id: str = Header(default="anonymous"),
    x_user_role: str = Header(default="analyst"),
    x_tenant_id: str = Header(default="default"),
):
    auth = _resolve_auth(request, authorization, x_user_id, x_user_role, x_tenant_id)
    if isinstance(auth, JSONResponse):
        return auth
    store = get_governance_store()
    try:
        outcome = store.cancel_job(job_id, auth.user_id, auth.role, tenant_id=auth.tenant_id)
    except PermissionError as exc:
        return problem_response(403, "Cross-Tenant Access Denied", str(exc), instance=str(request.url.path))
    if outcome == "not_found":
        return problem_response(404, "Analysis Job Not Found", f"No analysis job with ID '{job_id}'.", instance=str(request.url.path))
    if outcome == "already_terminal":
        return problem_response(409, "Job Already Terminal", f"Analysis job '{job_id}' cannot be cancelled because it has finished.", instance=str(request.url.path))
    return store.get_job(job_id, include_result=False, tenant_id=auth.tenant_id)


@app.get("/v1/analysis-jobs/{job_id}/results")
async def get_v1_analysis_job_results(
    job_id: str,
    request: Request,
    authorization: str | None = Header(default=None),
    x_user_id: str = Header(default="anonymous"),
    x_user_role: str = Header(default="analyst"),
    x_tenant_id: str = Header(default="default"),
):
    auth = _resolve_auth(request, authorization, x_user_id, x_user_role, x_tenant_id)
    if isinstance(auth, JSONResponse):
        return auth
    store = get_governance_store()
    try:
        job = store.get_job(job_id, include_result=True, tenant_id=auth.tenant_id)
    except PermissionError as exc:
        return problem_response(403, "Cross-Tenant Access Denied", str(exc), instance=str(request.url.path))
    if job is None:
        return problem_response(404, "Analysis Job Not Found", f"No analysis job with ID '{job_id}'.", instance=str(request.url.path))
    if job["status"] != "COMPLETED":
        return problem_response(409, "Results Not Available", f"Analysis job '{job_id}' is in state '{job['status']}'.", instance=str(request.url.path))
    return {"job_id": job_id, "status": job["status"], "result": job.get("result")}


@app.post("/v1/approvals", status_code=201)
async def create_approval_endpoint(
    payload: dict,
    request: Request,
    authorization: str | None = Header(default=None),
    x_user_id: str = Header(default="anonymous"),
    x_user_role: str = Header(default="modeler"),
    x_tenant_id: str = Header(default="default"),
):
    auth = _resolve_auth(request, authorization, x_user_id, x_user_role, x_tenant_id)
    if isinstance(auth, JSONResponse):
        return auth
    store = get_governance_store()
    try:
        return store.record_approval(
            model_version_id=str(payload["model_version_id"]),
            reviewer_id=auth.user_id,
            reviewer_role=auth.role,
            professional_auth=str(payload.get("professional_auth", "")),
            code_editions=[str(c) for c in payload.get("code_editions", [])],
            decision=str(payload.get("decision", "APPROVED")),
            notes=str(payload.get("notes", "")),
            analysis_job_id=payload.get("analysis_job_id"),
            tenant_id=auth.tenant_id,
        )
    except PermissionError as exc:
        return problem_response(403, "Approval Forbidden", str(exc), instance=str(request.url.path))
    except (KeyError, ValueError) as exc:
        return problem_response(422, "Invalid Approval Request", str(exc), instance=str(request.url.path))


@app.get("/v1/approvals")
async def list_approvals_endpoint(
    request: Request,
    authorization: str | None = Header(default=None),
    x_user_id: str = Header(default="anonymous"),
    x_user_role: str = Header(default="modeler"),
    x_tenant_id: str = Header(default="default"),
):
    auth = _resolve_auth(request, authorization, x_user_id, x_user_role, x_tenant_id)
    if isinstance(auth, JSONResponse):
        return auth
    return {"approvals": get_governance_store().list_approvals(tenant_id=auth.tenant_id)}


@app.get("/v1/audit-events")
async def list_audit_events_endpoint(
    request: Request,
    limit: int = 100,
    authorization: str | None = Header(default=None),
    x_user_id: str = Header(default="anonymous"),
    x_user_role: str = Header(default="modeler"),
    x_tenant_id: str = Header(default="default"),
):
    auth = _resolve_auth(request, authorization, x_user_id, x_user_role, x_tenant_id)
    if isinstance(auth, JSONResponse):
        return auth
    return {"events": get_governance_store().list_audit_events(limit=limit, tenant_id=auth.tenant_id)}

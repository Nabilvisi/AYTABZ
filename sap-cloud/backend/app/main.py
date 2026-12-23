import os

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from sap_cloud_shared import StructuralModel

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
from .nonlinear import p_delta, pushover
from .design import check_steel_member, design_reinforced_concrete, optimize_steel_section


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
    return linear_static_detailed(model).model_dump()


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
        _, periods, _ = run_modal_tuples(model)
        sa_list = [design_spectrum_sa(t, sds, sd1, tl) * (ie / r) for t in periods]
        result = response_spectrum(model, sa_list).model_dump()
        result["parameters"] = {
            "sds": sds,
            "sd1": sd1,
            "tl": tl,
            "r": r,
            "ie": ie,
        }
        return result
    result = response_spectrum(model, payload.get("spectrum", []))
    return result.model_dump()


@app.post("/analysis/pushover")
async def pushover_analysis(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    return pushover(model, payload.get("steps", 20)).model_dump()


@app.post("/analysis/p-delta")
async def p_delta_analysis(payload: dict) -> dict:
    model = _validate_model(payload["model"])
    return p_delta(model, payload.get("load_factor", 1.0)).model_dump()


@app.post("/design/steel")
async def steel_design(payload: dict) -> dict:
    try:
        return check_steel_member(
            payload["member_id"],
            payload["axial_demand"],
            payload["moment_demand"],
            payload.get("designation", "W12X40"),
            payload.get("fy_mpa", 345.0),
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

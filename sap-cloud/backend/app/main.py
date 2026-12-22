import os

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from .s2k import parse_s2k, serialize_s2k
from .solver import AnalysisRequest, SolverJobRunner
from .agent import AgentResponse, run_agent
from .analysis import linear_static, response_spectrum
from .nonlinear import p_delta, pushover
from .design import check_steel_member, design_reinforced_concrete, optimize_steel_section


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
    from sap_cloud_shared import StructuralModel
    parsed = StructuralModel.model_validate(model)
    return {"text": serialize_s2k(parsed, unit_system)}


@app.post("/agent/run")
async def agent_run(payload: dict) -> dict:
    prompt = payload["prompt"]
    model = payload.get("model")
    selected_member_id = payload.get("selected_member_id")
    if model is not None:
        from sap_cloud_shared import StructuralModel
        model = StructuralModel.model_validate(model)
    return run_agent(prompt, model, selected_member_id=selected_member_id).model_dump()


@app.post("/analysis/modal")
async def modal_analysis(payload: dict) -> dict:
    from sap_cloud_shared import StructuralModel
    model = StructuralModel.model_validate(payload["model"])
    from .analysis import modal_analysis
    frequencies, periods, participation = modal_analysis(model)
    return {
        "frequencies": frequencies,
        "periods": periods,
        "participation_ratios": participation,
    }


@app.post("/analysis/spectrum")
async def spectrum_analysis(payload: dict) -> dict:
    from sap_cloud_shared import StructuralModel
    model = StructuralModel.model_validate(payload["model"])
    result = response_spectrum(model, payload.get("spectrum", []))
    return result.model_dump()


@app.post("/analysis/pushover")
async def pushover_analysis(payload: dict) -> dict:
    from sap_cloud_shared import StructuralModel
    model = StructuralModel.model_validate(payload["model"])
    return pushover(model, payload.get("steps", 20)).model_dump()


@app.post("/analysis/p-delta")
async def p_delta_analysis(payload: dict) -> dict:
    from sap_cloud_shared import StructuralModel
    model = StructuralModel.model_validate(payload["model"])
    return p_delta(model, payload.get("load_factor", 1.0)).model_dump()


@app.post("/design/steel")
async def steel_design(payload: dict) -> dict:
    return check_steel_member(
        payload["member_id"],
        payload["axial_demand"],
        payload["moment_demand"],
        payload.get("designation", "W12X40"),
        payload.get("fy_mpa", 345.0),
    ).model_dump()


@app.post("/design/concrete")
async def concrete_design(payload: dict) -> dict:
    return design_reinforced_concrete(
        payload["member_id"],
        payload["width"],
        payload["depth"],
        payload["factored_moment"],
        payload["factored_shear"],
        payload.get("fy_mpa", 420.0),
        payload.get("fc_mpa", 28.0),
    ).model_dump()

from __future__ import annotations

import asyncio
import uuid
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from sap_cloud_shared import StructuralModel

from .fea_kernel import (
    SOLVER_VERSION,
    assemble_system,
    compute_equilibrium_residual,
    compute_member_forces,
    compute_model_hash,
    solve_displacements,
    solve_modal,
    utc_timestamp_now,
)


class SolverStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class AnalysisRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: StructuralModel
    analysis: str = "linear_static"
    load_case_id: str | None = None


class AnalysisProgress(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: str
    status: SolverStatus
    progress: float = Field(ge=0, le=100)
    message: str = ""


class JobResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: str
    status: SolverStatus
    displacements: dict[str, list[float]] = Field(default_factory=dict)
    reactions: dict[str, list[float]] = Field(default_factory=dict)
    member_forces: dict[str, list[float]] = Field(default_factory=dict)
    modal: dict[str, list[float] | list[list[float]]] = Field(default_factory=dict)
    base_shear: list[float] = Field(default_factory=list)
    roof_displacement: list[float] = Field(default_factory=list)
    model_hash: str = ""
    solver_version: str = SOLVER_VERSION
    units: str = "SI"
    equilibrium_residual: float = 0.0
    timestamp_utc: str = ""
    error: str | None = None


class SolverBackend(ABC):
    name: str

    @abstractmethod
    async def analyze(
        self,
        request: AnalysisRequest,
        progress: "ProgressCallback",
    ) -> JobResult:
        raise NotImplementedError


ProgressCallback = Any


def _pattern_factors_for_request(request: AnalysisRequest) -> dict[str, float] | None:
    if request.load_case_id is None:
        return None
    case = next((c for c in request.model.load_cases if c.id == request.load_case_id), None)
    if case is None:
        raise ValueError(f"Unknown load_case_id '{request.load_case_id}'")
    return case.load_patterns


class DirectStiffnessBackend(SolverBackend):
    name = "direct_stiffness"

    async def analyze(self, request: AnalysisRequest, progress: ProgressCallback) -> JobResult:
        await progress(10, "Assembling 6-DOF frame and shell stiffness matrix")
        model = request.model
        factors = _pattern_factors_for_request(request)
        system = assemble_system(model, factors)

        await progress(50, "Solving 6-DOF global equilibrium system")
        u = solve_displacements(system)
        reactions = system.stiffness @ u - system.force
        residual = compute_equilibrium_residual(system, u)

        displacements_by_joint = {
            joint_id: u[index * 6 : index * 6 + 6].tolist()
            for joint_id, index in system.joint_index.items()
        }
        reactions_by_joint = {
            joint_id: reactions[index * 6 : index * 6 + 6].tolist()
            for joint_id, index in system.joint_index.items()
        }

        await progress(85, "Computing 6-DOF member end forces")
        member_forces = compute_member_forces(system, model, u)

        await progress(100, "Analysis complete")
        return JobResult(
            job_id="",
            status=SolverStatus.COMPLETED,
            displacements=displacements_by_joint,
            reactions=reactions_by_joint,
            member_forces=member_forces,
            model_hash=compute_model_hash(model),
            solver_version=SOLVER_VERSION,
            units="SI",
            equilibrium_residual=residual,
            timestamp_utc=utc_timestamp_now(),
        )


class ModalSolverBackend(DirectStiffnessBackend):
    name = "modal"

    async def analyze(self, request: AnalysisRequest, progress: ProgressCallback) -> JobResult:
        result = await super().analyze(request, progress)
        await progress(92, "Solving generalized eigenvalue problem K*phi = omega^2*M*phi")
        system = assemble_system(request.model)
        frequencies, periods, participation, mode_shapes = solve_modal(system)
        return result.model_copy(
            update={
                "modal": {
                    "frequencies": frequencies,
                    "periods": periods,
                    "participation_ratios": participation,
                    "mode_shapes": mode_shapes,
                }
            }
        )


class SolverJobRunner:
    def __init__(self) -> None:
        self._jobs: dict[str, JobResult] = {}
        self._progress: dict[str, AnalysisProgress] = {}
        self._listeners: dict[str, list[asyncio.Queue[str]]] = {}
        self._backends: dict[str, SolverBackend] = {
            "direct_stiffness": DirectStiffnessBackend(),
            "pynite": DirectStiffnessBackend(),
            "opensees": DirectStiffnessBackend(),
            "modal": ModalSolverBackend(),
        }

    def register(self, name: str, backend: SolverBackend) -> None:
        self._backends[name] = backend

    async def submit(self, request: AnalysisRequest, backend_name: str = "direct_stiffness") -> str:
        job_id = str(uuid.uuid4())
        self._progress[job_id] = AnalysisProgress(
            job_id=job_id,
            status=SolverStatus.QUEUED,
            progress=0,
            message="Queued",
        )
        self._jobs[job_id] = JobResult(job_id=job_id, status=SolverStatus.QUEUED)
        self._listeners[job_id] = []
        asyncio.create_task(self._run(job_id, request, backend_name))
        return job_id

    async def _run(self, job_id: str, request: AnalysisRequest, backend_name: str) -> None:
        backend = self._backends.get(backend_name)
        if backend is None:
            await self._fail(job_id, f"Unknown solver backend '{backend_name}'")
            return
        self._progress[job_id] = AnalysisProgress(job_id=job_id, status=SolverStatus.RUNNING, progress=0)

        async def progress(value: float, message: str) -> None:
            update = AnalysisProgress(
                job_id=job_id,
                status=SolverStatus.RUNNING,
                progress=value,
                message=message,
            )
            self._progress[job_id] = update
            for queue in self._listeners[job_id]:
                await queue.put(update.model_dump_json())

        try:
            result = await backend.analyze(request, progress)
            result = result.model_copy(update={"job_id": job_id, "status": SolverStatus.COMPLETED})
            self._jobs[job_id] = result
            self._progress[job_id] = AnalysisProgress(
                job_id=job_id,
                status=SolverStatus.COMPLETED,
                progress=100,
                message="Completed",
            )
        except Exception as exc:
            await self._fail(job_id, str(exc))

    async def _fail(self, job_id: str, message: str) -> None:
        self._jobs[job_id] = JobResult(job_id=job_id, status=SolverStatus.FAILED, error=message)
        failed = AnalysisProgress(job_id=job_id, status=SolverStatus.FAILED, progress=100, message=message)
        self._progress[job_id] = failed
        for queue in self._listeners.get(job_id, []):
            await queue.put(failed.model_dump_json())

    def status(self, job_id: str) -> AnalysisProgress:
        if job_id not in self._progress:
            raise KeyError(job_id)
        return self._progress[job_id]

    def result(self, job_id: str) -> JobResult:
        if job_id not in self._jobs:
            raise KeyError(job_id)
        return self._jobs[job_id]

    async def stream(self, job_id: str) -> AsyncIterator[str]:
        if job_id not in self._progress:
            raise KeyError(job_id)
        queue: asyncio.Queue[str] = asyncio.Queue()
        self._listeners[job_id].append(queue)
        yield self._progress[job_id].model_dump_json()
        while self._progress[job_id].status in (SolverStatus.QUEUED, SolverStatus.RUNNING):
            item = await queue.get()
            yield item

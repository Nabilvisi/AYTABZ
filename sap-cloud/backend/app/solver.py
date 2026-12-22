from __future__ import annotations

import asyncio
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from enum import Enum
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.linalg import eig

from sap_cloud_shared import (
    CircularSection,
    IShapeSection,
    RectangularSection,
    StructuralModel,
    WShapeSection,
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


def _section_properties(model: StructuralModel, section_id: str) -> tuple[float, float, float]:
    section = next((item for item in model.frame_sections if item.id == section_id), None)
    if section is None:
        raise ValueError(f"Unknown frame section '{section_id}'")
    material = next((item for item in model.materials if item.id == section.material_id), None)
    if material is None:
        raise ValueError(f"Unknown material '{section.material_id}'")
    if isinstance(section, RectangularSection):
        area = section.width * section.height
        inertia = section.width * section.height**3 / 12
    elif isinstance(section, CircularSection):
        area = np.pi * section.diameter**2 / 4
        inertia = np.pi * section.diameter**4 / 64
    elif isinstance(section, IShapeSection):
        area = section.width * section.flange_thickness * 2 + section.web_thickness * section.depth
        inertia = section.width * section.depth**3 / 12
    elif isinstance(section, WShapeSection):
        area = 0.01
        inertia = 1e-6
    else:
        area = 0.01
        inertia = 1e-6
    return area, inertia, material.elastic_modulus


class DirectStiffnessBackend(SolverBackend):
    name = "direct_stiffness"

    async def analyze(self, request: AnalysisRequest, progress: ProgressCallback) -> JobResult:
        await progress(5, "Assembling stiffness matrix")
        model = request.model
        joint_ids = [joint.id for joint in model.joints]
        joint_index = {joint_id: index for index, joint_id in enumerate(joint_ids)}
        dof = len(joint_ids) * 3
        stiffness = np.zeros((dof, dof))
        mass = np.zeros((dof, dof))
        force = np.zeros(dof)

        for frame in model.frames:
            i = joint_index[frame.joint_i_id]
            j = joint_index[frame.joint_j_id]
            joint_i = model.joints[i]
            joint_j = model.joints[j]
            dx = np.array(joint_j.position) - np.array(joint_i.position)
            length = float(np.linalg.norm(dx))
            if length <= 0:
                raise ValueError(f"Zero-length frame '{frame.id}'")
            axis = dx / length
            area, _, modulus = _section_properties(model, frame.section_id)
            local = (area * modulus / length) * np.outer(axis, axis)
            indices = list(range(i * 3, i * 3 + 3)) + list(range(j * 3, j * 3 + 3))
            global_stiffness = np.zeros((6, 6))
            global_stiffness[:3, :3] = local
            global_stiffness[:3, 3:] = -local
            global_stiffness[3:, :3] = -local
            global_stiffness[3:, 3:] = local
            for row_local, row_global in enumerate(indices):
                for column_local, column_global in enumerate(indices):
                    stiffness[row_global, column_global] += global_stiffness[row_local, column_local]

            material = next((item for item in model.materials if item.id ==
                             next(section.material_id for section in model.frame_sections if section.id == frame.section_id)))
            lumped_mass = material.density * area * length / 2
            for joint in (i, j):
                for axis_index in range(3):
                    mass[joint * 3 + axis_index, joint * 3 + axis_index] += lumped_mass

        await progress(35, "Applying restraints")
        restrained_dofs: set[int] = set()
        restraint_by_id = {item.id: item for item in model.restraints}
        for joint in model.joints:
            joint_index_value = joint_index[joint.id]
            restraint = restraint_by_id.get(joint.restraint_id) if joint.restraint_id else None
            if restraint:
                for axis_index, fixed in enumerate(restraint.fixed[:3]):
                    if fixed:
                        restrained_dofs.add(joint_index_value * 3 + axis_index)

        await progress(55, "Solving static system")
        for load in model.frame_loads:
            frame = next((item for item in model.frames if item.id == load.frame_id), None)
            if frame is None:
                continue
            i = joint_index[frame.joint_i_id]
            j = joint_index[frame.joint_j_id]
            if load.values:
                equivalent = float(load.values[0])
                force[i * 3 + 2] -= equivalent
                force[j * 3 + 2] -= equivalent
            if load.direction == "P":
                force[i * 3] -= float(load.values[0]) if load.values else 0
                force[j * 3] -= float(load.values[0]) if load.values else 0

        free = np.array(sorted(set(range(dof)) - restrained_dofs), dtype=int)
        displacements = np.zeros(dof)
        if free.size:
            reduced = stiffness[np.ix_(free, free)]
            rhs = force[free]
            try:
                displacements[free] = np.linalg.solve(reduced, rhs)
            except np.linalg.LinAlgError as exc:
                displacements[free] = np.linalg.lstsq(reduced, rhs, rcond=None)[0]

        reactions = stiffness @ displacements - force
        displacements_by_joint = {
            joint_id: displacements[index * 3:index * 3 + 3].tolist() + [0.0, 0.0, 0.0]
            for joint_id, index in joint_index.items()
        }
        reactions_by_joint = {
            joint_id: reactions[index * 3:index * 3 + 3].tolist() + [0.0, 0.0, 0.0]
            for joint_id, index in joint_index.items()
        }

        await progress(85, "Computing member forces")
        member_forces: dict[str, list[float]] = {}
        for frame in model.frames:
            i = joint_index[frame.joint_i_id]
            j = joint_index[frame.joint_j_id]
            joint_i = model.joints[i]
            joint_j = model.joints[j]
            axis = (np.array(joint_j.position) - np.array(joint_i.position))
            length = float(np.linalg.norm(axis))
            axis = axis / length
            extension = axis @ (displacements[j * 3:j * 3 + 3] - displacements[i * 3:i * 3 + 3])
            area, _, modulus = _section_properties(model, frame.section_id)
            axial = area * modulus * extension / length
            member_forces[frame.id] = [axial, 0.0, 0.0, 0.0, 0.0, 0.0]

        await progress(100, "Analysis complete")
        return JobResult(
            job_id="",
            status=SolverStatus.COMPLETED,
            displacements=displacements_by_joint,
            reactions=reactions_by_joint,
            member_forces=member_forces,
        )


class ModalSolverBackend(DirectStiffnessBackend):
    name = "modal"

    async def analyze(self, request: AnalysisRequest, progress: ProgressCallback) -> JobResult:
        result = await super().analyze(request, progress)
        await progress(90, "Estimating modal frequencies")
        model = request.model
        frequencies = [1.0]
        periods = [1.0]
        participation = [100.0]
        for frame in model.frames:
            area, inertia, modulus = _section_properties(model, frame.section_id)
            joint_i = next(joint for joint in model.joints if joint.id == frame.joint_i_id)
            joint_j = next(joint for joint in model.joints if joint.id == frame.joint_j_id)
            length = float(np.linalg.norm(np.array(joint_j.position) - np.array(joint_i.position)))
            if length > 0:
                frequency = np.sqrt(modulus * inertia / (area * length**4))
                frequencies.append(float(frequency))
                periods.append(float(1 / frequency) if frequency > 0 else 0.0)
        return result.model_copy(update={
            "modal": {
                "frequencies": frequencies,
                "periods": periods,
                "participation_ratios": participation,
                "mode_shapes": [],
            }
        })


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
        self._progress[job_id] = AnalysisProgress(
            job_id=job_id,
            status=SolverStatus.FAILED,
            progress=100,
            message=message,
        )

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
        self._listeners.setdefault(job_id, []).append(queue)
        yield self._progress[job_id].model_dump_json()
        try:
            while True:
                yield await queue.get()
                if self._progress[job_id].status in (SolverStatus.COMPLETED, SolverStatus.FAILED):
                    break
        finally:
            self._listeners[job_id].remove(queue)

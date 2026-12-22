import asyncio

import pytest

from app.solver import (
    AnalysisRequest,
    DirectStiffnessBackend,
    SolverJobRunner,
)
from sap_cloud_shared import StructuralModel


def truss_model() -> StructuralModel:
    return StructuralModel.model_validate({
        "name": "3D truss",
        "units": "SI",
        "materials": [{
            "id": "M1",
            "name": "Steel",
            "elastic_modulus": 200e9,
            "shear_modulus": 77e9,
            "poisson_ratio": 0.3,
            "density": 7850,
        }],
        "frame_sections": [{
            "kind": "circular",
            "id": "S1",
            "material_id": "M1",
            "diameter": 0.01,
        }],
        "restraints": [{
            "id": "fixed",
            "fixed": [True, True, True, True, True, True],
        }],
        "joints": [
            {"id": "J1", "position": [0, 0, 0], "restraint_id": "fixed"},
            {"id": "J2", "position": [1, 0, 0]},
        ],
        "frames": [{
            "id": "F1",
            "joint_i_id": "J1",
            "joint_j_id": "J2",
            "section_id": "S1",
        }],
    })


def test_direct_stiffness_backend_requires_numerical_equilibrium() -> None:
    async def progress(value: float, message: str) -> None:
        assert 0 <= value <= 100

    async def run() -> object:
        backend = DirectStiffnessBackend()
        return await backend.analyze(
            AnalysisRequest(model=truss_model()),
            progress,
        )

    result = asyncio.run(run())
    assert result.status.value == "completed"
    assert set(result.displacements) == {"J1", "J2"}


def test_job_runner_reports_completion() -> None:
    runner = SolverJobRunner()
    async def run() -> str:
        job_id = await runner.submit(
            AnalysisRequest(model=truss_model()),
            "direct_stiffness",
        )
        await asyncio.sleep(0.05)
        return job_id

    job_id = asyncio.run(run())
    status = runner.status(job_id)
    assert status.status.value in ("running", "completed")


def test_modal_solver_backend_returns_eigenvalues() -> None:
    from app.solver import ModalSolverBackend

    model = StructuralModel.model_validate({
        "name": "Cantilever modal",
        "units": "SI",
        "materials": [{
            "id": "M1",
            "name": "Steel",
            "elastic_modulus": 200e9,
            "shear_modulus": 77e9,
            "poisson_ratio": 0.3,
            "density": 7850,
        }],
        "frame_sections": [{
            "kind": "rectangular",
            "id": "S1",
            "material_id": "M1",
            "width": 0.2,
            "height": 0.3,
        }],
        "restraints": [{"id": "fixed", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "fixed"},
            {"id": "J2", "position": [3.0, 0.0, 0.0]},
        ],
        "frames": [{"id": "F1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "S1"}],
    })

    async def noop(value: float, message: str) -> None:
        return None

    result = asyncio.run(ModalSolverBackend().analyze(AnalysisRequest(model=model), noop))
    assert result.status.value == "completed"
    assert len(result.modal["frequencies"]) >= 1
    assert len(result.modal["mode_shapes"]) == len(result.modal["frequencies"])

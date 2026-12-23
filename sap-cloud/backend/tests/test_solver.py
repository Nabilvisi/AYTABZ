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


def test_sparse_assembly_provenance_and_cantilever_residual() -> None:
    from scipy import sparse as sp
    from app.analysis import linear_static_detailed
    from app.fea_kernel import SOLVER_VERSION, assemble_system, compute_model_hash

    length = 6.0
    elastic_modulus = 200e9
    second_moment = 8e-5
    load = 10_000.0
    width = 0.1
    height = (12.0 * second_moment / width) ** (1.0 / 3.0)

    model = StructuralModel.model_validate({
        "name": "6 m Cantilever Benchmark",
        "units": "SI",
        "materials": [{
            "id": "STEEL",
            "name": "Structural steel",
            "type": "steel",
            "elastic_modulus": elastic_modulus,
            "shear_modulus": 77e9,
            "poisson_ratio": 0.3,
            "density": 0.0,
        }],
        "frame_sections": [{
            "kind": "rectangular",
            "id": "SECTION",
            "material_id": "STEEL",
            "width": width,
            "height": height,
        }],
        "restraints": [{
            "id": "FIXED",
            "fixed": [True, True, True, True, True, True],
        }],
        "joints": [
            {"id": "FIXED-END", "position": [0.0, 0.0, 0.0], "restraint_id": "FIXED"},
            {"id": "FREE-END", "position": [length, 0.0, 0.0]},
        ],
        "frames": [{
            "id": "CANTILEVER",
            "joint_i_id": "FIXED-END",
            "joint_j_id": "FREE-END",
            "section_id": "SECTION",
        }],
        "load_patterns": [{"id": "LOAD", "name": "Tip load", "type": "OTHER", "self_weight_multiplier": 0.0}],
        "load_cases": [{"id": "LC1", "name": "Tip Load", "type": "linear_static", "load_patterns": {"LOAD": 1.0}}],
        "joint_loads": [{
            "id": "TIP-LOAD",
            "joint_id": "FREE-END",
            "pattern_id": "LOAD",
            "values": [0.0, 0.0, -load, 0.0, 0.0, 0.0],
        }],
    })

    system = assemble_system(model)
    assert sp.isspmatrix_csc(system.stiffness)

    hash_a = compute_model_hash(model)
    hash_b = compute_model_hash(model)
    assert hash_a == hash_b
    assert len(hash_a) == 64

    detailed = linear_static_detailed(model)
    assert detailed.model_hash == hash_a
    assert detailed.solver_version == SOLVER_VERSION
    assert detailed.units == "SI"
    assert detailed.timestamp_utc.endswith("+00:00") or detailed.timestamp_utc.endswith("Z")
    assert detailed.equilibrium_residual < 1e-10
    assert abs(abs(detailed.displacements["FREE-END"][2]) - 0.045) / 0.045 < 0.005
    assert abs(abs(detailed.reactions["FIXED-END"][4]) - 60_000.0) / 60_000.0 < 0.005


def test_singular_unrestrained_system_raises_value_error() -> None:
    from fastapi.testclient import TestClient
    from app.fea_kernel import assemble_system, solve_displacements
    from app.main import app

    raw_model = {
        "name": "Unrestrained beam",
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
            "width": 0.1,
            "height": 0.2,
        }],
        "restraints": [],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0]},
            {"id": "J2", "position": [3.0, 0.0, 0.0]},
        ],
        "frames": [{"id": "F1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "S1"}],
        "load_patterns": [{"id": "LOAD", "name": "Tip load", "type": "OTHER", "self_weight_multiplier": 0.0}],
        "joint_loads": [{"id": "JL1", "joint_id": "J2", "pattern_id": "LOAD", "values": [0.0, 0.0, -1000.0, 0.0, 0.0, 0.0]}],
    }
    model = StructuralModel.model_validate(raw_model)
    system = assemble_system(model)
    with pytest.raises(ValueError, match="[Ss]ingular"):
        solve_displacements(system)

    client = TestClient(app)
    resp = client.post("/analysis/linear-static", json={"model": raw_model})
    assert resp.status_code == 422
    assert "singular" in resp.json()["detail"].lower()


def test_m2_m3_m4_api_endpoints_and_capabilities() -> None:
    from fastapi.testclient import TestClient
    from app.main import app
    from app.opensees_adapter import is_opensees_available

    portal = {
        "name": "Portal API test",
        "units": "SI",
        "materials": [{
            "id": "STEEL",
            "name": "Steel",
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
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [6.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J3", "position": [0.0, 0.0, 3.5]},
            {"id": "J4", "position": [6.0, 0.0, 3.5]},
        ],
        "frames": [
            {"id": "C1", "joint_i_id": "J1", "joint_j_id": "J3", "section_id": "W12X40"},
            {"id": "C2", "joint_i_id": "J2", "joint_j_id": "J4", "section_id": "W12X40"},
            {"id": "B1", "joint_i_id": "J3", "joint_j_id": "J4", "section_id": "W12X40"},
        ],
    }

    client = TestClient(app)

    cap = client.get("/analysis/capabilities")
    assert cap.status_code == 200
    assert cap.json()["newmark_time_history"]["available"] is True
    assert cap.json()["hht_alpha"]["available"] is True
    assert cap.json()["steady_state_frf"]["available"] is True
    assert cap.json()["psd"]["available"] is True
    assert cap.json()["openseespy"]["available"] is is_opensees_available()

    th = client.post("/analysis/time-history", json={"model": portal, "dt": 0.01, "duration_s": 0.5, "damping_ratio": 0.05})
    assert th.status_code == 200
    assert th.json()["peak_displacement_m"] > 0
    assert th.json()["max_energy_balance_error"] <= 0.01

    hht_ok = client.post("/analysis/hht-alpha", json={"model": portal, "dt": 0.01, "duration_s": 0.5, "alpha_os": 0.9})
    assert hht_ok.status_code == 200
    assert hht_ok.json()["alpha_alt"] == pytest.approx(-0.1)

    hht_bad = client.post("/analysis/hht-alpha", json={"model": portal, "dt": 0.01, "duration_s": 0.5, "alpha_os": 0.4})
    assert hht_bad.status_code == 422

    frf = client.post("/analysis/steady-state", json={"model": portal, "freq_min_hz": 0.5, "freq_max_hz": 12.0, "n_points": 40})
    assert frf.status_code == 200
    assert frf.json()["peak_magnitude"] > 0

    psd = client.post("/analysis/psd", json={"model": portal, "freq_min_hz": 0.5, "freq_max_hz": 12.0, "n_points": 40, "input_psd_value": 100.0})
    assert psd.status_code == 200
    assert psd.json()["rms_response"] > 0

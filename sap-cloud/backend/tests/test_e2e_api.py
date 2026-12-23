from fastapi.testclient import TestClient

from app.agent import prompt_to_structural_model
from app.analysis import linear_static, linear_static_detailed
from app.design import AISC_W_SHAPES, check_steel_member, optimize_steel_section
from app.fea_kernel import W_SHAPE_CATALOG
from app.main import _parse_allowed_origins, app
from app.postprocess import design_demands
from app.s2k import parse_s2k
from sap_cloud_shared import StructuralModel


def test_w_shape_catalog_is_expanded_and_consistent() -> None:
    assert AISC_W_SHAPES is W_SHAPE_CATALOG
    assert len(W_SHAPE_CATALOG) >= 24
    expected_families = ("W8", "W10", "W12", "W14", "W16", "W18", "W21", "W24")
    for prefix in expected_families:
        assert any(name.startswith(prefix) for name in W_SHAPE_CATALOG), f"Missing {prefix} shapes"
    for name, props in W_SHAPE_CATALOG.items():
        assert set(props.keys()) >= {"area", "depth", "ix", "iy", "j", "weight", "bf", "tf", "tw", "sx", "zx"}, name
        assert all(val > 0 for val in props.values()), name
    assert abs(W_SHAPE_CATALOG["W8X18"]["zx"] - 0.000278580088) < 1e-12
    assert abs(W_SHAPE_CATALOG["W14X68"]["zx"] - 0.00188451236) < 1e-12


def test_end_to_end_agent_linear_static_steel_check_and_s2k_export(monkeypatch) -> None:
    # Force deterministic mode regardless of host environment keys
    for key in (
        "SAP_LLM_PROVIDER",
        "SAP_LLM_API_KEY",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENROUTER_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)

    client = TestClient(app)

    # 1. /agent/run creates a validated model, runs 6-DOF linear_static, and performs steel checks
    agent_resp = client.post(
        "/agent/run",
        json={
            "prompt": "Create a 6 m by 3.5 m steel portal frame, analyze it, and run AISC steel design check",
        },
    )
    assert agent_resp.status_code == 200
    payload = agent_resp.json()
    assert payload["provider_used"] == "deterministic"
    assert "create_model_from_spec" in payload["tools_invoked"]
    assert "run_analysis" in payload["tools_invoked"]
    assert "run_steel_design" in payload["tools_invoked"]
    assert payload["model"] is not None
    assert payload["analysis_summary"] is not None
    assert len(payload["design_checks"]) == 3

    # 2. Verify the returned model solves identically through 6-DOF linear_static
    model = StructuralModel.model_validate(payload["model"])
    static_res = linear_static(model)
    assert set(static_res.member_forces.keys()) == {"C1", "C2", "B1"}
    for frame_id, forces in static_res.member_forces.items():
        assert len(forces) == 6
        assert forces == payload["analysis_summary"]["member_forces"][frame_id]

    # 3. Verify check_steel_member matches /design/steel endpoint for every frame (envelope demands)
    detailed = linear_static_detailed(model)
    demands = design_demands(detailed.member_stations)
    for check in payload["design_checks"]:
        frame_id = check["member_id"]
        axial = demands[frame_id]["axial"]
        moment = demands[frame_id]["moment"]
        direct_check = check_steel_member(frame_id, axial, moment, designation="W12X40")
        assert abs(direct_check.ratio - check["ratio"]) < 1e-9

        api_check = client.post(
            "/design/steel",
            json={
                "member_id": frame_id,
                "axial_demand": axial,
                "moment_demand": moment,
                "designation": "W12X40",
            },
        )
        assert api_check.status_code == 200
        assert api_check.json()["status"] == direct_check.status
        assert abs(api_check.json()["ratio"] - direct_check.ratio) < 1e-9

    # 4. Verify expanded catalog shapes work end-to-end via /design/steel and optimizer
    beam_check = client.post(
        "/design/steel",
        json={
            "member_id": "B1",
            "axial_demand": 150_000.0,
            "moment_demand": 220_000.0,
            "designation": "W24X84",
        },
    )
    assert beam_check.status_code == 200
    assert beam_check.json()["status"] == "PASS"
    rec = optimize_steel_section(150_000.0, 220_000.0)
    assert rec in AISC_W_SHAPES
    assert check_steel_member("B1", 150_000.0, 220_000.0, designation=rec).status == "PASS"

    # 5. Export the validated model via /export/s2k and round-trip parse it
    export_resp = client.post(
        "/export/s2k",
        json={"model": payload["model"], "unit_system": "SI"},
    )
    assert export_resp.status_code == 200
    s2k_text = export_resp.json()["text"]
    assert 'TABLE "PROGRAM CONTROL"' in s2k_text
    assert 'TABLE "JOINT COORDINATES"' in s2k_text
    assert 'TABLE "CONNECTIVITY - FRAME"' in s2k_text
    assert "W12X40" in s2k_text

    reparsed = parse_s2k(s2k_text)
    assert len(reparsed.joints) == len(model.joints)
    assert len(reparsed.frames) == len(model.frames)


def test_cors_and_allowed_origins_parsing(monkeypatch) -> None:
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://app.example.com/, http://localhost:3000 ")
    assert _parse_allowed_origins() == ["https://app.example.com", "http://localhost:3000"]

    client = TestClient(app)
    resp = client.options(
        "/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:3000"


def test_agent_uses_expanded_w_shape_from_model_spec(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("SAP_LLM_API_KEY", raising=False)
    monkeypatch.delenv("SAP_LLM_PROVIDER", raising=False)

    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    model.frame_sections[0].designation = "W18X50"  # type: ignore[union-attr]
    client = TestClient(app)
    resp = client.post(
        "/agent/run",
        json={"prompt": "Analyze and check steel design", "model": model.model_dump()},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["design_checks"]) == 3
    # Confirm capacity matches W18X50 area * 345 MPa rather than falling back to W12X40
    expected_capacity = W_SHAPE_CATALOG["W18X50"]["area"] * 345.0 * 1e6
    assert abs(data["design_checks"][0]["capacity"] - expected_capacity) < 1e-3

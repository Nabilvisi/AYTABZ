from app.agent import prompt_to_structural_model, run_agent, validate_structural_sanity
from app.analysis import response_spectrum
from app.design import AISC_W_SHAPES, check_steel_member, design_reinforced_concrete, optimize_steel_section
from app.nonlinear import p_delta, pushover
from sap_cloud_shared import StructuralModel


def simple_model() -> StructuralModel:
    return StructuralModel.model_validate({
        "name": "Test",
        "joints": [
            {"id": "J1", "position": [0, 0, 0], "restraint_id": "FIX"},
            {"id": "J2", "position": [1, 0, 0]},
        ],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "frames": [],
    })


def test_modal_and_spectrum_are_verified_shapes() -> None:
    model = prompt_to_structural_model("Create a 6 m by 3 m steel frame")
    result = response_spectrum(model, [0.4, 0.3, 0.2])
    assert len(result.periods) >= 1
    assert len(result.frequencies) == len(result.periods)
    assert len(result.participation_ratios) == len(result.periods)


def test_nonlinear_results_are_convergent() -> None:
    model = prompt_to_structural_model("Create a portal frame")
    p_delta_result = p_delta(model)
    pushover_result = pushover(model)
    assert p_delta_result.converged
    assert pushover_result.converged
    assert len(pushover_result.base_shears) == len(pushover_result.roof_displacements)


def test_steel_and_concrete_design_checks() -> None:
    steel = check_steel_member("B1", 100e3, 10e3)
    assert steel.status in ("PASS", "FAIL")
    chosen = optimize_steel_section(100e3, 10e3)
    assert chosen in AISC_W_SHAPES
    assert check_steel_member("B1", 100e3, 10e3, designation=chosen).status == "PASS"
    assert chosen == "W8X18"
    concrete = design_reinforced_concrete("C1", 0.4, 0.6, 180e3, 80e3)
    assert concrete.required_flexural_steel >= 0


def test_agent_never_reports_unverified_solver_force() -> None:
    model = prompt_to_structural_model("Create a 6 m frame")
    result = run_agent("What are the member forces?", model, selected_member_id="B1")
    assert "run_analysis" in result.tools_invoked
    assert "query_member_forces" in result.tools_invoked
    assert result.analysis_summary is not None
    assert "B1" in result.analysis_summary["member_forces"]
    assert validate_structural_sanity(model) == []


def test_agent_runs_steel_design_and_external_llm_provider(monkeypatch) -> None:
    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [{
                    "message": {
                        "content": '{"actions": ["run_analysis", "run_steel_design", "optimize_sections"], "explanation": "Checked portal frame under gravity load."}'
                    }
                }]
            }

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, *args, **kwargs) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("app.agent.httpx.Client", FakeClient)

    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    result = run_agent("Analyze and check steel design", model)
    assert result.provider_used.startswith("openai:")
    assert "run_analysis" in result.tools_invoked
    assert "run_steel_design" in result.tools_invoked
    assert len(result.design_checks) == len(model.frames)


def test_resolve_llm_config_with_explicit_provider_and_gemini_key(monkeypatch) -> None:
    from app.agent import resolve_llm_config

    monkeypatch.setenv("SAP_LLM_PROVIDER", "gemini")
    monkeypatch.delenv("SAP_LLM_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("SAP_LLM_MODEL", "gemini-3.5-flash-lite")

    cfg = resolve_llm_config()
    assert cfg is not None
    assert cfg.provider == "gemini"
    assert cfg.api_key == "test-gemini-key"
    assert cfg.model == "gemini-3.5-flash-lite"


# ---------------------------------------------------------------------------
# Multi-turn, bilingual intents, modifications, templates, and postprocess
# ---------------------------------------------------------------------------

import math
import pytest
from fastapi.testclient import TestClient

from app.agent import AgentMessage
from app.analysis import design_spectrum_sa, linear_static, linear_static_detailed
from app.fea_kernel import W_SHAPE_CATALOG
from app.main import app
from app.s2k import parse_s2k, serialize_s2k


@pytest.fixture
def deterministic_env(monkeypatch):
    for key in (
        "SAP_LLM_PROVIDER",
        "SAP_LLM_API_KEY",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENROUTER_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)


def test_agent_passes_history_to_external_llm(monkeypatch, deterministic_env) -> None:
    captured: dict = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [{
                    "message": {
                        "content": '{"actions": ["general_qa"], "answer": "History received."}'
                    }
                }]
            }

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, *args, **kwargs) -> FakeResponse:
            captured["json"] = kwargs.get("json")
            return FakeResponse()

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("app.agent.httpx.Client", FakeClient)

    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    hist = [
        AgentMessage(role="user", content="First question"),
        AgentMessage(role="assistant", content="First answer"),
    ]
    result = run_agent("Follow up question", model, history=hist)
    assert result.provider_used.startswith("openai:")
    msgs = captured["json"]["messages"]
    assert msgs[0]["role"] == "system"
    assert msgs[1] == {"role": "user", "content": "First question"}
    assert msgs[2] == {"role": "assistant", "content": "First answer"}
    assert msgs[3]["role"] == "user"
    assert "Follow up question" in msgs[3]["content"]


def test_agent_endpoint_accepts_history(deterministic_env) -> None:
    client = TestClient(app)
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    resp = client.post(
        "/agent/run",
        json={
            "prompt": "apa itu D/C ratio?",
            "model": model.model_dump(),
            "history": [
                {"role": "user", "content": "halo"},
                {"role": "assistant", "content": "Halo!"},
            ],
        },
    )
    assert resp.status_code == 200
    assert resp.json()["intent"] == "general_qa"


def test_indonesian_dc_ratio_qa_no_regeneration_or_boilerplate(deterministic_env) -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    res = run_agent("apa itu D/C ratio?", model)
    assert "create_model_from_spec" not in res.tools_invoked
    assert res.model is not None
    assert [j.position for j in res.model.joints] == [j.position for j in model.joints]
    assert "D/C" in res.message
    assert ("rasio" in res.message.lower()) or ("kapasitas" in res.message.lower())
    assert "Verified 6-DOF" not in res.message
    assert res.intent == "general_qa"


def test_modify_section_indonesian_w14x68(deterministic_env) -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    res = run_agent("ganti B1 ke W14X68", model)
    assert "modify_members" in res.tools_invoked
    assert res.model is not None
    sec_by_id = {s.id: s for s in res.model.frame_sections}
    b1 = next(f for f in res.model.frames if f.id == "B1")
    c1 = next(f for f in res.model.frames if f.id == "C1")
    assert getattr(sec_by_id[b1.section_id], "designation") == "W14X68"
    assert getattr(sec_by_id[c1.section_id], "designation") == "W12X40"


def test_modify_section_english_w14x90(deterministic_env) -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    res = run_agent("change C1 to W14X90", model)
    assert "modify_members" in res.tools_invoked
    assert res.model is not None
    sec_by_id = {s.id: s for s in res.model.frame_sections}
    c1 = next(f for f in res.model.frames if f.id == "C1")
    assert getattr(sec_by_id[c1.section_id], "designation") == "W14X90"


def test_modify_unknown_designation_leaves_model_unchanged(deterministic_env) -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    res = run_agent("change B1 to W99X1", model)
    assert res.model is not None
    assert "modify_members" not in res.tools_invoked
    assert res.model.model_dump() == model.model_dump()
    assert "W" in res.message and "not in the AISC catalog" in res.message


def test_modify_distributed_load_indonesian(deterministic_env) -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    res = run_agent("ubah beban jadi 25 kN/m", model)
    assert "update_loads" in res.tools_invoked
    assert res.model is not None
    dist = [fl for fl in res.model.frame_loads if fl.type == "distributed"]
    assert dist
    assert all(fl.values[0] == pytest.approx(-25_000.0) for fl in dist)


def test_modify_span_and_height(deterministic_env) -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    res_span = run_agent("change span to 8 m", model)
    assert res_span.model is not None
    j2 = next(j for j in res_span.model.joints if j.id == "J2")
    j3 = next(j for j in res_span.model.joints if j.id == "J3")
    assert j2.position[0] == pytest.approx(8.0)
    assert j3.position[2] == pytest.approx(3.5)

    res_h = run_agent("ubah tinggi jadi 4 m", res_span.model)
    assert res_h.model is not None
    j3_h = next(j for j in res_h.model.joints if j.id == "J3")
    j2_h = next(j for j in res_h.model.joints if j.id == "J2")
    assert j3_h.position[2] == pytest.approx(4.0)
    assert j2_h.position[0] == pytest.approx(8.0)


def test_analyze_preserves_modified_model(deterministic_env) -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    mod = run_agent("change span to 8 m", model).model
    assert mod is not None
    res = run_agent("analyze", mod)
    assert "create_model_from_spec" not in res.tools_invoked
    assert res.model is not None
    j2 = next(j for j in res.model.joints if j.id == "J2")
    assert j2.position[0] == pytest.approx(8.0)
    assert res.analysis_summary is not None


def test_greeting_preserves_model_and_no_boilerplate(deterministic_env) -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    res = run_agent("hello", model)
    assert res.intent == "greeting"
    assert res.model is not None
    assert res.model.model_dump() == model.model_dump()
    assert "Verified 6-DOF" not in res.message


def test_multi_story_templates(deterministic_env) -> None:
    res_id = run_agent("buat portal 3 lantai 2 bay")
    assert res_id.model is not None
    assert len(res_id.model.joints) == 12
    assert len(res_id.model.frames) == 15
    assert validate_structural_sanity(res_id.model) == []
    det = linear_static_detailed(res_id.model)
    assert math.isfinite(det.max_displacement_m) and det.max_displacement_m < 0.1

    res_en = run_agent("Create a 2 story 3 bay frame with 6 m bays and 3.5 m story height")
    assert res_en.model is not None
    assert len(res_en.model.joints) == 12
    assert len(res_en.model.frames) == 14
    assert max(j.position[0] for j in res_en.model.joints) == pytest.approx(18.0)


def test_cantilever_template_closed_form(deterministic_env) -> None:
    res = run_agent("create a 4 m cantilever beam with 10 kN point load at the tip")
    assert res.model is not None
    # Verify closed-form tip deflection PL^3/(3EI) with self-weight disabled
    no_sw_data = res.model.model_dump()
    no_sw_data["load_patterns"][0]["self_weight_multiplier"] = 0.0
    det = linear_static_detailed(StructuralModel.model_validate(no_sw_data))
    L = 4.0
    P = 10_000.0
    E = 200e9
    I = W_SHAPE_CATALOG["W12X40"]["ix"]
    expected = P * L**3 / (3.0 * E * I)
    tip_uz = abs(det.displacements["J2"][2])
    assert abs(tip_uz - expected) / expected < 0.01


def test_truss_2d_and_3d_templates(deterministic_env) -> None:
    res2 = run_agent("create a 12 m 2D Pratt truss with 6 panels and 10 kN load")
    assert res2.model is not None
    det2 = linear_static_detailed(res2.model)
    assert math.isfinite(det2.max_displacement_m) and det2.max_displacement_m < 0.1
    P = 10_000.0
    L = 12.0
    for fid, fvals in det2.member_forces.items():
        assert abs(fvals[4]) < 1e-3 * P * L, fid
        assert abs(fvals[5]) < 1e-3 * P * L, fid
    total_rz = sum(v[2] for v in det2.reactions.values())
    assert total_rz == pytest.approx(6 * P, rel=1e-6)

    res3 = run_agent("create a 12 m 3D space truss with 6 panels")
    assert res3.model is not None
    det3 = linear_static_detailed(res3.model)
    assert math.isfinite(det3.max_displacement_m) and det3.max_displacement_m < 0.1


def test_explain_mode_1(deterministic_env) -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    res = run_agent("explain mode 1", model)
    assert "run_modal" in res.tools_invoked
    assert "Hz" in res.message
    assert "1" in res.message


def test_why_did_member_fail_and_pass(deterministic_env) -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    res_pass = run_agent("why did B1 fail?", model)
    assert "PASS" in res_pass.message.upper()

    heavy = run_agent("set load to 300 kN/m", model).model
    assert heavy is not None
    res_fail = run_agent("why did B1 fail?", heavy)
    assert "B1" in res_fail.message
    assert "D/C" in res_fail.message
    assert "FAIL" in res_fail.message.upper()
    assert res_fail.design_checks
    assert any(c.get("recommended_section") for c in res_fail.design_checks)


def test_followup_member_force_query(deterministic_env) -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    hist = [
        AgentMessage(role="user", content="What are the member forces of B1?"),
        AgentMessage(role="assistant", content="B1 forces reported."),
    ]
    res = run_agent("what about C1?", model, history=hist)
    assert "query_member_forces" in res.tools_invoked
    assert "C1" in res.message
    assert "kN" in res.message


def test_aisc_buckling_ltb_shear_and_interaction_breakdowns() -> None:
    compression = check_steel_member(
        "C1", 500_000.0, 20_000.0, "W12X40", 345.0,
        length_m=3.0, k_factor=1.0, lb_m=3.0, cb=1.0,
    )
    assert compression.axial_ratio > 0
    assert compression.phi_pn > 0
    assert compression.governing_equation in ("H1-1a", "H1-1b")

    h1a = check_steel_member("C2", 2_000_000.0, 10_000.0, "W12X40", 345.0)
    h1b = check_steel_member("C3", 100_000.0, 10_000.0, "W12X40", 345.0)
    assert h1a.axial_ratio >= 0.2
    assert h1b.axial_ratio < 0.2

    shear = check_steel_member("B1", 0.0, 0.0, "W12X40", 345.0, shear_demand=1.0e9)
    assert shear.shear_ratio > 1.0
    assert shear.status == "FAIL"


def test_concrete_column_endpoint(deterministic_env) -> None:
    client = TestClient(app)
    resp = client.post("/design/concrete-column", json={
        "member_id": "C1",
        "width": 0.40,
        "depth": 0.50,
        "axial_demand": 1.0e6,
        "moment_demand": 200_000.0,
        "fy_mpa": 420.0,
        "fc_mpa": 28.0,
        "reinforcement_ratio": 0.02,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] in ("PASS", "FAIL")
    assert len(data["phi_curve"]) >= 4
    assert all(point["phi"] >= 0.65 for point in data["phi_curve"])


def test_load_combinations_and_cqc() -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    model_data = model.model_dump()
    model_data["combinations"] = [{"id": "ULS", "name": "ULS", "factors": {"LC1": 1.2}}]
    model = StructuralModel.model_validate(model_data)
    det = linear_static_detailed(model)
    assert det.case_results
    assert det.governing_envelope
    assert det.combinations
    combo = next(iter(det.combinations.values()))
    for station in combo["member_stations"].values():
        assert len(station["xi"]) == len(station["x"]) == len(station["disp"])
        assert len(station["M2"]) == len(station["M3"]) == len(station["x"])
    srss = response_spectrum(model, [0.4, 0.3, 0.2], "SRSS", 0.05)
    cqc = response_spectrum(model, [0.4, 0.3, 0.2], "CQC", 0.05)
    assert srss.base_shear >= 0
    assert cqc.combination_method == "CQC"


def test_llm_modify_model_ignores_bogus_model_spec(monkeypatch, deterministic_env) -> None:
    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [{
                    "message": {
                        "content": (
                            '{"actions": ["modify_model"], "explanation": "Upgrading B1.", '
                            '"model_spec": {"name": "Bogus", "joints": []}, '
                            '"modifications": {"section_changes": [{"members": ["B1"], "designation": "W18X50"}]}}'
                        )
                    }
                }]
            }

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, *args, **kwargs) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("app.agent.httpx.Client", FakeClient)

    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    res = run_agent("upgrade B1", model)
    assert res.model is not None
    assert len(res.model.joints) == len(model.joints)
    sec_by_id = {s.id: s for s in res.model.frame_sections}
    b1 = next(f for f in res.model.frames if f.id == "B1")
    assert getattr(sec_by_id[b1.section_id], "designation") == "W18X50"


def test_llm_general_qa_skips_analysis(monkeypatch, deterministic_env) -> None:
    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [{
                    "message": {
                        "content": '{"actions": ["general_qa"], "answer": "Steel yields around 345 MPa for A992."}'
                    }
                }]
            }

    class FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def post(self, *args, **kwargs) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr("app.agent.httpx.Client", FakeClient)

    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    res = run_agent("What is Fy for A992?", model)
    assert "A992" in res.message
    assert "run_analysis" not in res.tools_invoked


def test_fixed_fixed_beam_stations_closed_form() -> None:
    E = 200e9
    b, h = 0.2, 0.4
    I = b * h**3 / 12.0
    L = 6.0
    w = 12_000.0
    model = StructuralModel.model_validate({
        "name": "Fixed-fixed UDL",
        "materials": [{"id": "S", "name": "Steel", "type": "steel", "elastic_modulus": E, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 0.0}],
        "frame_sections": [{"kind": "rectangular", "id": "R1", "material_id": "S", "width": b, "height": h}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "J1", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "J2", "position": [L, 0.0, 0.0], "restraint_id": "FIX"},
        ],
        "frames": [{"id": "F1", "joint_i_id": "J1", "joint_j_id": "J2", "section_id": "R1"}],
        "load_patterns": [{"id": "DL", "name": "Dead", "type": "DEAD", "self_weight_multiplier": 0.0}],
        "frame_loads": [{
            "id": "L1", "frame_id": "F1", "pattern_id": "DL",
            "type": "distributed", "direction": "V3", "relative_positions": [0.0, 1.0], "values": [-w],
        }],
    })
    det = linear_static_detailed(model, n_stations=11)
    st = det.member_stations["F1"]
    m2_0 = st["M2"][0]
    m2_mid = st["M2"][5]
    uz_mid = st["disp"][5][2]
    assert abs(m2_0) == pytest.approx(w * L**2 / 12.0, rel=1e-6)
    assert abs(m2_mid) == pytest.approx(w * L**2 / 24.0, rel=1e-6)
    assert m2_0 * m2_mid < 0
    assert abs(uz_mid) == pytest.approx(w * L**4 / (384.0 * E * I), rel=1e-6)

    portal = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    assert linear_static_detailed(portal).member_forces == linear_static(portal).member_forces


def test_cantilever_station_matches_nodal_tip_disp() -> None:
    model = prompt_to_structural_model("create a 4 m cantilever beam with 10 kN point load at the tip")
    det = linear_static_detailed(model)
    last_disp = det.member_stations["B1"]["disp"][-1]
    nodal = det.displacements["J2"][:3]
    for a, b in zip(last_disp, nodal):
        assert a == pytest.approx(b, abs=1e-12)


def test_p_delta_detailed_fields() -> None:
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    res = p_delta(model)
    assert set(res.displacements.keys()) == {j.id for j in model.joints}
    assert res.amplification >= 0.99
    assert "B1" in res.member_displacements


def test_design_spectrum_sa_and_endpoint() -> None:
    sds, sd1, tl = 0.8, 0.4, 8.0
    assert design_spectrum_sa(0.0, sds, sd1, tl) == pytest.approx(0.4 * sds)
    assert design_spectrum_sa(0.3, sds, sd1, tl) == pytest.approx(sds)
    assert design_spectrum_sa(1.0, sds, sd1, tl) == pytest.approx(sd1)
    assert design_spectrum_sa(10.0, sds, sd1, tl) == pytest.approx(sd1 * tl / 100.0)

    client = TestClient(app)
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    resp = client.post(
        "/analysis/spectrum",
        json={"model": model.model_dump(), "parameters": {"sds": sds, "sd1": sd1, "tl": tl, "r": 2.0, "ie": 1.0}},
    )
    assert resp.status_code == 200
    data = resp.json()
    for t, sa in zip(data["periods"], data["pseudo_accelerations"]):
        assert sa == pytest.approx(design_spectrum_sa(t, sds, sd1, tl) * 0.5, rel=1e-9)


def test_modal_and_linear_static_endpoints() -> None:
    client = TestClient(app)
    model = prompt_to_structural_model("Create a 6 m by 3.5 m steel portal frame")
    m_resp = client.post("/analysis/modal", json={"model": model.model_dump()})
    assert m_resp.status_code == 200
    m_data = m_resp.json()
    assert m_data["mode_shapes"]
    assert set(m_data["mode_shapes"][0].keys()) == {"J1", "J2", "J3", "J4"}

    ls_resp = client.post("/analysis/linear-static", json={"model": model.model_dump()})
    assert ls_resp.status_code == 200
    ls_data = ls_resp.json()
    assert "B1" in ls_data["member_stations"]


def test_aci_318_concrete_design_accuracy() -> None:
    b, h, fc, fy, mu = 0.3, 0.5, 28.0, 420.0, 150e3
    d = 0.9 * h
    rn = mu / (0.9 * b * d * d) / 1e6
    rho = (0.85 * fc / fy) * (1.0 - math.sqrt(1.0 - 2.0 * rn / (0.85 * fc)))
    expected_as = rho * b * d

    low_v = design_reinforced_concrete("B1", b, h, mu, 30e3, fy_mpa=fy, fc_mpa=fc)
    assert low_v.required_flexural_steel == pytest.approx(expected_as, rel=1e-3)
    assert low_v.shear_stirrups_spacing == 0.0
    assert low_v.status == "PASS"

    high_v = design_reinforced_concrete("B1", b, h, mu, 200e3, fy_mpa=fy, fc_mpa=fc)
    assert 0.0 < high_v.shear_stirrups_spacing <= d / 2.0
    assert high_v.status == "PASS"


def test_joint_load_equivalence_and_s2k_roundtrip() -> None:
    base_pt = prompt_to_structural_model("create a 4 m cantilever beam with 10 kN point load at the tip")
    j_data = base_pt.model_dump()
    j_data["frame_loads"] = []
    j_data["joint_loads"] = [{
        "id": "JL1",
        "joint_id": "J2",
        "pattern_id": "DL",
        "values": [0.0, 0.0, -10_000.0, 0.0, 0.0, 0.0],
    }]
    m_joint = StructuralModel.model_validate(j_data)
    r_pt = linear_static(base_pt)
    r_jl = linear_static(m_joint)
    assert r_jl.displacements["J2"][2] == pytest.approx(r_pt.displacements["J2"][2], rel=1e-9)

    s2k = serialize_s2k(m_joint, "SI")
    parsed = parse_s2k(s2k)
    assert len(parsed.joint_loads) == 1
    assert parsed.joint_loads[0].values[2] == pytest.approx(-10_000.0)


def test_steel_design_unknown_section_returns_422() -> None:
    client = TestClient(app)
    resp = client.post(
        "/design/steel",
        json={"member_id": "B1", "axial_demand": 0.0, "moment_demand": 1000.0, "designation": "W99X1"},
    )
    assert resp.status_code == 422



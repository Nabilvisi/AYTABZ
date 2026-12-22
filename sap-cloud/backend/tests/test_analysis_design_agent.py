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


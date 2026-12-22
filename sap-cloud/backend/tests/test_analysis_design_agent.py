from app.agent import prompt_to_structural_model, run_agent, validate_structural_sanity
from app.analysis import response_spectrum
from app.design import check_steel_member, design_reinforced_concrete, optimize_steel_section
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
    assert optimize_steel_section(100e3, 10e3) in (
        "W8X24",
        "W10X33",
        "W12X40",
    )
    concrete = design_reinforced_concrete("C1", 0.4, 0.6, 180e3, 80e3)
    assert concrete.required_flexural_steel >= 0


def test_agent_never_reports_unverified_solver_force() -> None:
    model = prompt_to_structural_model("Create a 6 m frame")
    result = run_agent("What are the member forces?", model)
    assert "force" not in result.message.lower() or "solver" in result.message.lower()
    assert "query_member_forces" in result.tools_invoked
    assert validate_structural_sanity(model) == []

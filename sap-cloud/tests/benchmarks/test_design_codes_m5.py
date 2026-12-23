"""Milestone M5 Indonesian SNI design-code benchmarks."""

import pytest

from app.sni_design import (
    CODE_REGISTRY,
    eurocode2_concrete_beam,
    eurocode3_steel_check,
    optimize_sni_steel_section,
    sni_1726_seismic_elf,
    sni_1729_steel_interaction,
    sni_2847_concrete_beam,
    sni_2847_concrete_column,
    sni_7860_seismic_steel_check,
    sni_7972_steel_connection,
)


def test_code_registry_pins_indonesian_sni_editions() -> None:
    assert "SNI 1726:2019" in CODE_REGISTRY
    assert "SNI 1729:2020" in CODE_REGISTRY
    assert "SNI 2847:2019" in CODE_REGISTRY
    assert "SNI 7860:2020" in CODE_REGISTRY
    assert CODE_REGISTRY["SNI 1726:2019"]["edition"] == "2019"
    assert CODE_REGISTRY["SNI 1729:2020"]["edition"] == "2020"
    assert CODE_REGISTRY["SNI 2847:2019"]["status"] == "implemented_subset"
    assert CODE_REGISTRY["SNI 7860:2020"]["status"] == "implemented_subset"


def test_sni_1726_five_story_seismic_base_shear_benchmark() -> None:
    """Master prompt §15.3 five-story worked example: W=20,000 kN, Ta~0.795 s, Cs~0.0786, V~1,571.6 kN."""
    res = sni_1726_seismic_elf(
        story_weights_kn=[4000.0, 4000.0, 4000.0, 4000.0, 4000.0],
        story_heights_m=[4.0, 4.0, 4.0, 4.0, 4.0],
        sds=0.90,
        sd1=0.50,
        r_factor=8.0,
        ie_factor=1.0,
        ct=0.0724,
        x_exp=0.8,
        tl_s=8.0,
    )
    assert res.total_weight_kn == pytest.approx(20_000.0)
    assert abs(res.approximate_period_s - 0.795) / 0.795 <= 0.005
    assert abs(res.cs_governing - 0.0786) / 0.0786 <= 0.005
    assert abs(res.base_shear_kn - 1571.6) / 1571.6 <= 0.005
    assert sum(s.force_kn for s in res.stories) == pytest.approx(res.base_shear_kn, rel=1e-6)
    assert res.stories[-1].force_kn > res.stories[0].force_kn
    assert res.stories[0].story_shear_kn == pytest.approx(res.base_shear_kn, rel=1e-6)
    assert "SNI 1726:2019" in res.governing_clause
    assert len(res.calculation_trace) >= 5


def test_sni_1729_steel_h1_interaction_benchmark() -> None:
    """Master prompt §15.2 AISC/SNI H1-1a interaction target ~0.9288."""
    trace = sni_1729_steel_interaction(
        member_id="C1",
        pr_kn=400.0,
        pc_kn=1000.0,
        mrx_knm=595.0,
        mcx_knm=1000.0,
    )
    assert trace.code_name == "SNI 1729"
    assert trace.code_edition == "2020"
    assert "H1-1a" in trace.governing_clause
    assert abs(trace.utilization_ratio - 0.9288) <= 0.001
    assert trace.status == "PASS"

    # Low axial -> H1-1b branch
    low_ax = sni_1729_steel_interaction(
        member_id="B1",
        pr_kn=100.0,
        pc_kn=1000.0,
        mrx_knm=500.0,
        mcx_knm=1000.0,
    )
    assert "H1-1b" in low_ax.governing_clause
    assert low_ax.utilization_ratio == pytest.approx(0.55)


def test_sni_steel_optimizer_selects_lightest_passing_section() -> None:
    opt = optimize_sni_steel_section(
        axial_demand_n=150_000.0,
        moment_demand_nm=180_000.0,
        shear_demand_n=80_000.0,
        fy_mpa=345.0,
    )
    assert opt["found"] is True
    assert opt["check"]["status"] == "PASS"
    assert opt["check"]["utilization_ratio"] <= 1.0
    assert opt["candidates_evaluated"] >= 1


def test_sni_2847_concrete_beam_and_column_benchmarks() -> None:
    beam = sni_2847_concrete_beam(
        member_id="B1",
        width_m=0.35,
        depth_m=0.60,
        factored_moment_knm=180.0,
        factored_shear_kn=110.0,
        fc_mpa=28.0,
        fy_mpa=420.0,
    )
    assert beam.code_name == "SNI 2847"
    assert beam.code_edition == "2019"
    assert beam.status == "PASS"
    assert beam.provenance["as_req_mm2"] > 0.0
    assert beam.provenance["ld_mm"] > 0.0

    col_pass = sni_2847_concrete_column(
        member_id="C1",
        width_m=0.45,
        depth_m=0.45,
        axial_demand_kn=900.0,
        moment_demand_knm=120.0,
        reinforcement_ratio=0.02,
    )
    assert col_pass.code_name == "SNI 2847"
    assert col_pass.status == "PASS"

    col_bad_rho = sni_2847_concrete_column(
        member_id="C2",
        width_m=0.45,
        depth_m=0.45,
        axial_demand_kn=200.0,
        moment_demand_knm=50.0,
        reinforcement_ratio=0.005,  # below 0.01 minimum (§10.6.1.1)
    )
    assert col_bad_rho.status == "FAIL"
    assert any("10.6.1.1" in w for w in col_bad_rho.warnings)


def test_sni_7860_seismic_steel_smf_and_scwb_checks() -> None:
    smf_pass = sni_7860_seismic_steel_check(
        member_id="COL-1",
        designation="W14X68",
        ductility_class="SMF",
        fy_mpa=345.0,
        sum_mpc_knm=1400.0,
        sum_mpb_knm=1000.0,
    )
    assert smf_pass.code_name == "SNI 7860"
    assert smf_pass.code_edition == "2020"
    assert smf_pass.status == "PASS"
    assert smf_pass.provenance["mpe_knm"] > 0.0
    assert smf_pass.provenance["scwb_ratio"] == pytest.approx(1.4)

    scwb_fail = sni_7860_seismic_steel_check(
        member_id="COL-2",
        designation="W14X68",
        ductility_class="SMF",
        sum_mpc_knm=800.0,
        sum_mpb_knm=1000.0,  # < 1.0 violates §E3.4a
    )
    assert scwb_fail.status == "FAIL"
    assert "E3.4a" in scwb_fail.governing_clause


def test_sni_7972_connection_and_eurocode_2_3_checks() -> None:
    assert "SNI 7972:2020" in CODE_REGISTRY
    assert "EN 1993-1-1:2005" in CODE_REGISTRY
    assert "EN 1992-1-1:2004" in CODE_REGISTRY

    conn = sni_7972_steel_connection("CONN-1", shear_demand_kn=180.0, tension_demand_kn=60.0, n_bolts=4, bolt_diameter_mm=20.0)
    assert conn.code_name == "SNI 7972"
    assert conn.status == "PASS"

    ec3 = eurocode3_steel_check("B1", designation="W14X68", axial_demand_kn=300.0, moment_demand_knm=220.0, shear_demand_kn=90.0)
    assert ec3.code_name == "EN 1993-1-1"
    assert ec3.status == "PASS"

    ec2 = eurocode2_concrete_beam("RC1", width_m=0.35, depth_m=0.60, moment_demand_knm=160.0, shear_demand_kn=70.0, as_mm2=1400.0)
    assert ec2.code_name == "EN 1992-1-1"
    assert ec2.status == "PASS"

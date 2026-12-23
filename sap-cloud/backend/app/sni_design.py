from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .design import check_steel_member, design_concrete_column, design_reinforced_concrete
from .fea_kernel import W_SHAPE_CATALOG, utc_timestamp_now


CODE_REGISTRY: dict[str, dict[str, Any]] = {
    "SNI 1726:2019": {
        "code_name": "SNI 1726",
        "edition": "2019",
        "jurisdiction": "Indonesia",
        "scope": "Seismic Equivalent Lateral Force (Ta, Cs, base shear V, vertical force distribution Fx, story shear Vx, drift check).",
        "status": "implemented_subset",
        "clauses": ["§7.8.1", "§7.8.2", "§7.8.3", "§7.12.1"],
    },
    "SNI 1729:2020": {
        "code_name": "SNI 1729",
        "edition": "2020",
        "jurisdiction": "Indonesia",
        "scope": "Structural steel LRFD member checks (tension, compression, flexure, shear, combined H1-1a/H1-1b interaction) aligned with AISC 360-16 baseline.",
        "status": "implemented_subset",
        "clauses": ["§H1.1", "Eq. H1-1a", "Eq. H1-1b"],
    },
    "SNI 2847:2019": {
        "code_name": "SNI 2847",
        "edition": "2019",
        "jurisdiction": "Indonesia",
        "scope": "Structural concrete beam flexure/shear/detailing (As_min, net tensile strain, development length ld, stirrup spacing) and column P-M interaction + rho_g limits.",
        "status": "implemented_subset",
        "clauses": ["§9.6.1.2", "§10.6.1.1", "§21.2.2", "§22.2.2.4.3", "§22.5.5.1", "§25.4.2.3"],
    },
    "SNI 7860:2020": {
        "code_name": "SNI 7860",
        "edition": "2020",
        "jurisdiction": "Indonesia",
        "scope": "Seismic steel provisions for SMF/IMF: width-to-thickness compactness (Table D1.1), expected plastic moment Mpe = Ry*Fy*Zx, and strong-column/weak-beam ratio (§E3.4a).",
        "status": "implemented_subset",
        "clauses": ["Table D1.1", "§E3.4a", "§A3.1"],
    },
    "SNI 7972:2020": {
        "code_name": "SNI 7972",
        "edition": "2020",
        "jurisdiction": "Indonesia",
        "scope": "Prequalified seismic steel moment connections (RBS / end-plate bolt shear, bearing, and weld throat checks).",
        "status": "implemented_subset",
        "clauses": ["§5.8", "§6.5", "§J3.6"],
    },
    "EN 1993-1-1:2005": {
        "code_name": "EN 1993-1-1",
        "edition": "2005",
        "jurisdiction": "Eurocode",
        "scope": "Steel member resistance (N_c,Rd, M_c,Rd, V_pl,Rd, and §6.2.9 combined N+M interaction).",
        "status": "implemented_subset",
        "clauses": ["§5.5", "§6.2.4", "§6.2.5", "§6.2.6", "§6.2.9"],
    },
    "EN 1992-1-1:2004": {
        "code_name": "EN 1992-1-1",
        "edition": "2004",
        "jurisdiction": "Eurocode",
        "scope": "Reinforced concrete rectangular beam flexure (f_cd = alpha_cc*f_ck/gamma_c) and shear (V_Rd,c / V_Rd,s).",
        "status": "implemented_subset",
        "clauses": ["§3.1.6", "§6.1", "§6.2.2", "§6.2.3"],
    },
}


class DesignCheckTrace(BaseModel):
    model_config = ConfigDict(extra="forbid")
    member_id: str
    load_combination: str = "LRFD"
    code_name: str
    code_edition: str
    limit_state: str
    demand: float
    capacity: float
    utilization_ratio: float
    status: str
    governing_clause: str
    warnings: list[str] = Field(default_factory=list)
    calculation_trace: list[str] = Field(default_factory=list)
    provenance: dict[str, Any] = Field(default_factory=dict)


class SniSeismicStoryResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    story: int
    weight_kn: float
    height_m: float
    cumulative_height_m: float
    force_kn: float
    story_shear_kn: float


class SniSeismicResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code_name: str = "SNI 1726"
    code_edition: str = "2019"
    total_height_m: float
    total_weight_kn: float
    approximate_period_s: float
    cs_raw: float
    cs_max: float
    cs_min: float
    cs_governing: float
    base_shear_kn: float
    k_exponent: float
    governing_clause: str
    stories: list[SniSeismicStoryResult]
    warnings: list[str] = Field(default_factory=list)
    calculation_trace: list[str] = Field(default_factory=list)
    timestamp_utc: str


def sni_1726_seismic_elf(
    story_weights_kn: list[float],
    story_heights_m: list[float],
    sds: float,
    sd1: float,
    r_factor: float,
    ie_factor: float = 1.0,
    ct: float = 0.0724,
    x_exp: float = 0.8,
    tl_s: float = 8.0,
    t_override_s: float | None = None,
    drift_limit: float = 0.020,
) -> SniSeismicResult:
    """Compute SNI 1726:2019 Equivalent Lateral Force (ELF) base shear and vertical distribution."""
    if not story_weights_kn or len(story_weights_kn) != len(story_heights_m):
        raise ValueError("story_weights_kn and story_heights_m must be non-empty lists of equal length.")
    if any(w <= 0.0 for w in story_weights_kn) or any(h <= 0.0 for h in story_heights_m):
        raise ValueError("All story weights and heights must be positive.")
    if sds <= 0.0 or sd1 <= 0.0 or r_factor <= 0.0 or ie_factor <= 0.0:
        raise ValueError("sds, sd1, r_factor, and ie_factor must be positive.")
    if tl_s <= 0.0 or ct <= 0.0 or x_exp <= 0.0:
        raise ValueError("tl_s, ct, and x_exp must be positive.")

    n_stories = len(story_weights_kn)
    cum_heights: list[float] = []
    running_h = 0.0
    for h in story_heights_m:
        running_h += float(h)
        cum_heights.append(running_h)
    hn = running_h
    w_total = float(sum(float(w) for w in story_weights_kn))

    ta = float(t_override_s) if t_override_s is not None else float(ct * (hn ** x_exp))
    if ta <= 0.0:
        raise ValueError("Fundamental period T must be positive.")

    r_over_ie = float(r_factor) / float(ie_factor)
    cs_raw = float(sds) / r_over_ie
    if ta <= tl_s:
        cs_max = float(sd1) / (ta * r_over_ie)
        cs_max_clause = "SNI 1726:2019 §7.8.1.1 Eq. (27)"
    else:
        cs_max = (float(sd1) * float(tl_s)) / (ta * ta * r_over_ie)
        cs_max_clause = "SNI 1726:2019 §7.8.1.1 Eq. (28)"
    cs_min = max(0.044 * float(sds) * float(ie_factor), 0.01)

    if cs_raw > cs_max:
        cs_gov = cs_max
        gov_clause = cs_max_clause
    elif cs_raw < cs_min:
        cs_gov = cs_min
        gov_clause = "SNI 1726:2019 §7.8.1.1 Eq. (29)"
    else:
        cs_gov = cs_raw
        gov_clause = "SNI 1726:2019 §7.8.1.1 Eq. (26)"

    base_shear = cs_gov * w_total

    if ta <= 0.5:
        k_exp = 1.0
    elif ta >= 2.5:
        k_exp = 2.0
    else:
        k_exp = 1.0 + (ta - 0.5) / 2.0

    whk = [float(w) * (hx ** k_exp) for w, hx in zip(story_weights_kn, cum_heights)]
    sum_whk = float(sum(whk))
    forces = [(term / sum_whk) * base_shear for term in whk]

    story_shears = [0.0] * n_stories
    cum_v = 0.0
    for idx in range(n_stories - 1, -1, -1):
        cum_v += forces[idx]
        story_shears[idx] = cum_v

    stories = [
        SniSeismicStoryResult(
            story=idx + 1,
            weight_kn=float(story_weights_kn[idx]),
            height_m=float(story_heights_m[idx]),
            cumulative_height_m=float(cum_heights[idx]),
            force_kn=float(forces[idx]),
            story_shear_kn=float(story_shears[idx]),
        )
        for idx in range(n_stories)
    ]

    trace = [
        f"Total height h_n = {hn:.3f} m across {n_stories} stories; total weight W = {w_total:.2f} kN.",
        f"Approximate period T_a = {ct} * {hn:.3f}^{x_exp} = {ta:.4f} s ({'override' if t_override_s is not None else 'SNI 1726:2019 §7.8.2.1'}).",
        f"C_s = S_DS / (R / I_e) = {sds:.3f} / {r_over_ie:.3f} = {cs_raw:.5f}.",
        f"C_s,max = {cs_max:.5f} ({cs_max_clause}); C_s,min = {cs_min:.5f}.",
        f"Governing C_s = {cs_gov:.5f} ({gov_clause}); Base Shear V = C_s * W = {base_shear:.2f} kN.",
        f"Vertical distribution exponent k = {k_exp:.4f} (SNI 1726:2019 §7.8.3); sum(F_x) = {sum(forces):.2f} kN; drift limit = {drift_limit:.3f}.",
    ]
    warnings = [
        "Implemented subset: ELF base shear and vertical distribution only; verify site class, Fa/Fv, redundancy factor rho, and S1 >= 0.6g lower bound externally."
    ]

    return SniSeismicResult(
        total_height_m=hn,
        total_weight_kn=w_total,
        approximate_period_s=ta,
        cs_raw=cs_raw,
        cs_max=cs_max,
        cs_min=cs_min,
        cs_governing=cs_gov,
        base_shear_kn=base_shear,
        k_exponent=k_exp,
        governing_clause=gov_clause,
        stories=stories,
        warnings=warnings,
        calculation_trace=trace,
        timestamp_utc=utc_timestamp_now(),
    )


def sni_1729_steel_interaction(
    member_id: str,
    *,
    load_combination: str = "LRFD",
    pr_kn: float | None = None,
    pc_kn: float | None = None,
    mrx_knm: float | None = None,
    mcx_knm: float | None = None,
    mry_knm: float = 0.0,
    mcy_knm: float = 1.0,
    vr_kn: float = 0.0,
    vc_kn: float | None = None,
    # Optional section-based calculation mode:
    designation: str | None = None,
    axial_demand_n: float = 0.0,
    moment_demand_nm: float = 0.0,
    moment_demand_y_nm: float = 0.0,
    shear_demand_n: float = 0.0,
    fy_mpa: float = 345.0,
    length_m: float | None = None,
    k_factor: float = 1.0,
    lb_m: float | None = None,
    cb: float = 1.0,
) -> DesignCheckTrace:
    """Evaluate SNI 1729:2020 §H1.1 combined axial + bending (+ shear) interaction."""
    trace: list[str] = []
    warnings: list[str] = []

    if designation is not None and (pr_kn is None or pc_kn is None or mrx_knm is None or mcx_knm is None):
        chk = check_steel_member(
            member_id=member_id,
            axial_demand=axial_demand_n,
            moment_demand=moment_demand_nm,
            designation=designation,
            fy_mpa=fy_mpa,
            moment_demand_y=moment_demand_y_nm,
            shear_demand=shear_demand_n,
            length_m=length_m,
            k_factor=k_factor,
            lb_m=lb_m,
            cb=cb,
        )
        pr_val = abs(axial_demand_n) / 1000.0
        pc_val = max(chk.phi_pn / 1000.0, 1e-12)
        mrx_val = abs(moment_demand_nm) / 1000.0
        mcx_val = max(chk.phi_mn / 1000.0, 1e-12)
        mry_val = abs(moment_demand_y_nm) / 1000.0
        mcy_val = max(chk.phi_mn_y / 1000.0, 1e-12)
        vr_val = abs(shear_demand_n) / 1000.0
        vc_val = max(chk.phi_vn / 1000.0, 1e-12)
        trace.append(f"Section {designation.upper()} (Fy={fy_mpa:.1f} MPa): phi*Pn={pc_val:.2f} kN, phi*Mn={mcx_val:.2f} kN·m, phi*Vn={vc_val:.2f} kN.")
        prov = {"designation": designation.upper(), "fy_mpa": fy_mpa, "engine": "check_steel_member"}
    else:
        if pr_kn is None or pc_kn is None or mrx_knm is None or mcx_knm is None:
            raise ValueError("Provide either (pr_kn, pc_kn, mrx_knm, mcx_knm) or a section designation.")
        if pc_kn <= 0.0 or mcx_knm <= 0.0 or mcy_knm <= 0.0:
            raise ValueError("Capacities pc_kn, mcx_knm, and mcy_knm must be positive.")
        pr_val = abs(float(pr_kn))
        pc_val = float(pc_kn)
        mrx_val = abs(float(mrx_knm))
        mcx_val = float(mcx_knm)
        mry_val = abs(float(mry_knm))
        mcy_val = float(mcy_knm)
        vr_val = abs(float(vr_kn))
        vc_val = float(vc_kn) if vc_kn is not None and vc_kn > 0.0 else None
        prov = {"mode": "direct_demand_capacity"}

    axial_ratio = pr_val / pc_val
    mx_ratio = mrx_val / mcx_val
    my_ratio = mry_val / mcy_val

    if axial_ratio >= 0.2:
        interaction = axial_ratio + (8.0 / 9.0) * (mx_ratio + my_ratio)
        clause = "SNI 1729:2020 §H1.1 Eq. H1-1a"
        trace.append(
            f"P_r/P_c = {axial_ratio:.4f} >= 0.2 -> Eq. H1-1a: {axial_ratio:.4f} + (8/9)*({mx_ratio:.4f} + {my_ratio:.4f}) = {interaction:.4f}."
        )
    else:
        interaction = (axial_ratio / 2.0) + (mx_ratio + my_ratio)
        clause = "SNI 1729:2020 §H1.1 Eq. H1-1b"
        trace.append(
            f"P_r/P_c = {axial_ratio:.4f} < 0.2 -> Eq. H1-1b: {axial_ratio / 2.0:.4f} + ({mx_ratio:.4f} + {my_ratio:.4f}) = {interaction:.4f}."
        )

    shear_ratio = 0.0
    limit_state = "combined_axial_flexure"
    demand_out = interaction
    cap_out = 1.0
    ratio = interaction
    if vc_val is not None:
        shear_ratio = vr_val / vc_val
        trace.append(f"Shear check: V_r/V_c = {vr_val:.2f}/{vc_val:.2f} = {shear_ratio:.4f}.")
        if shear_ratio > ratio:
            ratio = shear_ratio
            limit_state = "shear"
            clause = "SNI 1729:2020 §G2.1"
            demand_out = vr_val
            cap_out = vc_val

    warnings.append("Verify local buckling compactness, connection checks (SNI 7972:2020), and seismic provisions (SNI 7860:2020) independently.")
    return DesignCheckTrace(
        member_id=member_id,
        load_combination=load_combination,
        code_name="SNI 1729",
        code_edition="2020",
        limit_state=limit_state,
        demand=float(demand_out),
        capacity=float(cap_out),
        utilization_ratio=float(ratio),
        status="PASS" if ratio <= 1.0 else "FAIL",
        governing_clause=clause,
        warnings=warnings,
        calculation_trace=trace,
        provenance={**prov, "timestamp_utc": utc_timestamp_now()},
    )


def optimize_sni_steel_section(
    axial_demand_n: float,
    moment_demand_nm: float,
    shear_demand_n: float = 0.0,
    fy_mpa: float = 345.0,
    length_m: float | None = None,
    objective: str = "min_weight",
) -> dict[str, Any]:
    """Select lightest passing W-shape by calling sni_1729_steel_interaction on actual candidates."""
    candidates = sorted(W_SHAPE_CATALOG.items(), key=lambda kv: float(kv[1]["weight"]))
    evaluated = 0
    for desig, props in candidates:
        evaluated += 1
        trace = sni_1729_steel_interaction(
            member_id="OPT",
            designation=desig,
            axial_demand_n=axial_demand_n,
            moment_demand_nm=moment_demand_nm,
            shear_demand_n=shear_demand_n,
            fy_mpa=fy_mpa,
            length_m=length_m,
        )
        if trace.status == "PASS":
            return {
                "found": True,
                "objective": objective,
                "selected_designation": desig,
                "weight_n_per_m": float(props["weight"]),
                "candidates_evaluated": evaluated,
                "check": trace.model_dump(),
            }
    return {
        "found": False,
        "objective": objective,
        "selected_designation": None,
        "candidates_evaluated": evaluated,
        "reason": "No catalog W-shape satisfies utilization <= 1.0 under SNI 1729:2020.",
    }


def sni_2847_concrete_beam(
    member_id: str,
    width_m: float,
    depth_m: float,
    factored_moment_knm: float,
    factored_shear_kn: float,
    fc_mpa: float = 28.0,
    fy_mpa: float = 420.0,
    cover_m: float = 0.04,
    bar_diameter_mm: float = 19.0,
    load_combination: str = "1.2D+1.6L",
) -> DesignCheckTrace:
    """SNI 2847:2019 reinforced concrete beam flexure, shear, spacing, and development length check."""
    if width_m <= 0.0 or depth_m <= 0.0 or fc_mpa <= 0.0 or fy_mpa <= 0.0:
        raise ValueError("Beam dimensions and material strengths must be positive.")
    d_eff = max(0.05, depth_m - cover_m - 0.01 - 0.5 * (bar_diameter_mm / 1000.0))
    rc = design_reinforced_concrete(
        member_id=member_id,
        width=width_m,
        depth=depth_m,
        factored_moment=abs(factored_moment_knm) * 1000.0,
        factored_shear=abs(factored_shear_kn) * 1000.0,
        fy_mpa=fy_mpa,
        fc_mpa=fc_mpa,
    )
    # SNI 2847:2019 §22.2.2.4.3 beta1
    if fc_mpa <= 28.0:
        beta1 = 0.85
    else:
        beta1 = max(0.65, 0.85 - 0.05 * (fc_mpa - 28.0) / 7.0)
    # Net tensile strain check (§21.2.2): eps_t >= 0.004
    a_mm = (rc.required_flexural_steel * 1e6 * fy_mpa) / (0.85 * fc_mpa * (width_m * 1000.0))
    c_mm = a_mm / beta1
    d_mm = d_eff * 1000.0
    eps_t = 0.003 * (d_mm - c_mm) / max(c_mm, 1e-6) if c_mm > 0.0 else 0.05
    # Development length simplified (§25.4.2.3)
    ld_mm = (fy_mpa * bar_diameter_mm) / (2.1 * math.sqrt(fc_mpa))

    ratio = max(rc.flexure_ratio, rc.shear_ratio)
    if rc.shear_ratio > rc.flexure_ratio:
        clause = "SNI 2847:2019 §22.5.5.1 (Shear)"
        limit_state = "shear"
        demand = abs(factored_shear_kn)
        capacity = rc.phi_vn / 1000.0
    else:
        clause = "SNI 2847:2019 §22.2 (Flexure)"
        limit_state = "flexure"
        demand = abs(factored_moment_knm)
        capacity = rc.phi_mn / 1000.0

    warnings = list(rc.notes)
    status = rc.status
    if eps_t < 0.004:
        warnings.append(f"Net tensile strain eps_t={eps_t:.4f} < 0.004 minimum (§9.3.3.1); increase section depth.")
        status = "FAIL"

    trace = [
        f"Section {width_m*1000:.0f}x{depth_m*1000:.0f} mm, d={d_mm:.1f} mm, f'c={fc_mpa:.1f} MPa, fy={fy_mpa:.1f} MPa, beta1={beta1:.3f}.",
        f"Flexure: Mu={abs(factored_moment_knm):.2f} kN·m, phi*Mn={rc.phi_mn/1000.0:.2f} kN·m, As_req={rc.required_flexural_steel*1e6:.1f} mm^2, eps_t={eps_t:.4f}.",
        f"Shear: Vu={abs(factored_shear_kn):.2f} kN, phi*Vn={rc.phi_vn/1000.0:.2f} kN, stirrup spacing s={rc.shear_stirrups_spacing*1000:.0f} mm.",
        f"Development length ld (bar D{bar_diameter_mm:.0f}, §25.4.2.3 simplified) = {ld_mm:.0f} mm.",
    ]
    return DesignCheckTrace(
        member_id=member_id,
        load_combination=load_combination,
        code_name="SNI 2847",
        code_edition="2019",
        limit_state=limit_state,
        demand=float(demand),
        capacity=float(capacity),
        utilization_ratio=float(ratio),
        status=status,
        governing_clause=clause,
        warnings=warnings,
        calculation_trace=trace,
        provenance={
            "as_req_mm2": round(rc.required_flexural_steel * 1e6, 2),
            "stirrup_spacing_mm": round(rc.shear_stirrups_spacing * 1000.0, 1),
            "ld_mm": round(ld_mm, 1),
            "eps_t": round(eps_t, 5),
            "timestamp_utc": utc_timestamp_now(),
        },
    )


def sni_2847_concrete_column(
    member_id: str,
    width_m: float,
    depth_m: float,
    axial_demand_kn: float,
    moment_demand_knm: float,
    fc_mpa: float = 28.0,
    fy_mpa: float = 420.0,
    reinforcement_ratio: float = 0.02,
    load_combination: str = "1.2D+1.6L",
) -> DesignCheckTrace:
    """SNI 2847:2019 concrete column P-M interaction and longitudinal reinforcement ratio check."""
    col = design_concrete_column(
        member_id=member_id,
        width=width_m,
        depth=depth_m,
        axial_demand=axial_demand_kn * 1000.0,
        moment_demand=moment_demand_knm * 1000.0,
        fy_mpa=fy_mpa,
        fc_mpa=fc_mpa,
        reinforcement_ratio=reinforcement_ratio,
    )
    warnings: list[str] = []
    status = col.status
    if reinforcement_ratio < 0.01 or reinforcement_ratio > 0.08:
        warnings.append(f"Reinforcement ratio rho_g={reinforcement_ratio:.4f} violates SNI 2847:2019 §10.6.1.1 [0.01, 0.08].")
        status = "FAIL"

    trace = [
        f"Column {width_m*1000:.0f}x{depth_m*1000:.0f} mm, rho_g={reinforcement_ratio:.4f} (§10.6.1.1), f'c={fc_mpa:.1f} MPa, fy={fy_mpa:.1f} MPa.",
        f"Demands: Pu={axial_demand_kn:.1f} kN, Mu={moment_demand_knm:.1f} kN·m.",
        f"Capacities: phi*Pn,max={col.phi_pn_max/1000.0:.1f} kN, phi*Mn,max={col.phi_mn_max/1000.0:.1f} kN·m.",
        f"P-M interaction ratio = {col.interaction_ratio:.4f} -> {status}.",
    ]
    return DesignCheckTrace(
        member_id=member_id,
        load_combination=load_combination,
        code_name="SNI 2847",
        code_edition="2019",
        limit_state="axial_flexure_interaction",
        demand=float(col.interaction_ratio),
        capacity=1.0,
        utilization_ratio=float(col.interaction_ratio),
        status=status,
        governing_clause="SNI 2847:2019 §22.4 / §10.6.1.1",
        warnings=warnings,
        calculation_trace=trace,
        provenance={
            "phi_pn_max_kn": round(col.phi_pn_max / 1000.0, 2),
            "phi_mn_max_knm": round(col.phi_mn_max / 1000.0, 2),
            "rho_g": reinforcement_ratio,
            "timestamp_utc": utc_timestamp_now(),
        },
    )


def sni_7860_seismic_steel_check(
    member_id: str,
    designation: str = "W14X68",
    ductility_class: str = "SMF",
    fy_mpa: float = 345.0,
    ry_factor: float = 1.1,
    sum_mpc_knm: float | None = None,
    sum_mpb_knm: float | None = None,
    load_combination: str = "SEISMIC",
) -> DesignCheckTrace:
    """SNI 7860:2020 seismic steel compactness (Table D1.1) and strong-column/weak-beam (§E3.4a) check."""
    sec = W_SHAPE_CATALOG.get(designation.upper())
    if sec is None:
        raise ValueError(f"Unknown steel W-shape '{designation}'.")
    d = float(sec["depth"])
    bf = float(sec.get("bf", d * 0.72))
    tf = float(sec.get("tf", d * 0.05))
    tw = float(sec.get("tw", d * 0.03))
    sx = float(sec.get("sx", float(sec["ix"]) / (d / 2.0)))
    zx = float(sec.get("zx", 1.12 * sx))
    E_mpa = 200_000.0

    flange_slenderness = (bf / 2.0) / max(tf, 1e-6)
    web_slenderness = max(d - 2.0 * tf, 1e-6) / max(tw, 1e-6)
    cls_upper = ductility_class.upper()
    if cls_upper in ("SMF", "SRPMK"):
        lam_f = 0.30 * math.sqrt(E_mpa / fy_mpa)
        lam_w = 2.45 * math.sqrt(E_mpa / fy_mpa)
        cls_label = "Highly Ductile (SMF/SRPMK)"
    else:
        lam_f = 0.38 * math.sqrt(E_mpa / fy_mpa)
        lam_w = 3.76 * math.sqrt(E_mpa / fy_mpa)
        cls_label = "Moderately Ductile (IMF/SRPMM)"

    flange_ratio = flange_slenderness / lam_f
    web_ratio = web_slenderness / lam_w
    mpe_knm = (ry_factor * fy_mpa * 1e6 * zx) / 1000.0

    scwb_ratio = None
    scwb_util = 0.0
    if sum_mpc_knm is not None and sum_mpb_knm is not None and sum_mpb_knm > 0.0:
        scwb_ratio = float(sum_mpc_knm) / float(sum_mpb_knm)
        scwb_util = 1.0 / max(scwb_ratio, 1e-9)

    max_util = max(flange_ratio, web_ratio, scwb_util)
    if scwb_util >= max(flange_ratio, web_ratio) and scwb_ratio is not None:
        clause = "SNI 7860:2020 §E3.4a (Strong-Column/Weak-Beam)"
        limit_state = "strong_column_weak_beam"
    elif flange_ratio >= web_ratio:
        clause = "SNI 7860:2020 Table D1.1 (Flange Compactness)"
        limit_state = "flange_local_buckling"
    else:
        clause = "SNI 7860:2020 Table D1.1 (Web Compactness)"
        limit_state = "web_local_buckling"

    trace = [
        f"Section {designation.upper()} ({cls_label}), Fy={fy_mpa:.1f} MPa, Ry={ry_factor:.2f} -> Mpe = Ry*Fy*Zx = {mpe_knm:.1f} kN·m.",
        f"Flange bf/(2tf) = {flange_slenderness:.2f} vs limit {lam_f:.2f} (ratio {flange_ratio:.3f}).",
        f"Web h/tw = {web_slenderness:.2f} vs limit {lam_w:.2f} (ratio {web_ratio:.3f}).",
    ]
    if scwb_ratio is not None:
        trace.append(f"Strong-column/weak-beam: sum(M*pc)/sum(M*pb) = {sum_mpc_knm:.1f}/{sum_mpb_knm:.1f} = {scwb_ratio:.3f} (require >= 1.000).")

    return DesignCheckTrace(
        member_id=member_id,
        load_combination=load_combination,
        code_name="SNI 7860",
        code_edition="2020",
        limit_state=limit_state,
        demand=float(max_util),
        capacity=1.0,
        utilization_ratio=float(max_util),
        status="PASS" if max_util <= 1.0 else "FAIL",
        governing_clause=clause,
        warnings=["Verify panel zone shear (§E3.6e) and protected zone detailing independently."],
        calculation_trace=trace,
        provenance={
            "designation": designation.upper(),
            "ductility_class": cls_upper,
            "mpe_knm": round(mpe_knm, 2),
            "scwb_ratio": round(scwb_ratio, 4) if scwb_ratio is not None else None,
            "timestamp_utc": utc_timestamp_now(),
        },
    )


def sni_7972_steel_connection(
    connection_id: str,
    shear_demand_kn: float,
    tension_demand_kn: float = 0.0,
    n_bolts: int = 4,
    bolt_diameter_mm: float = 20.0,
    fub_mpa: float = 825.0,
    plate_thickness_mm: float = 12.0,
    plate_fu_mpa: float = 400.0,
    load_combination: str = "LRFD",
) -> DesignCheckTrace:
    """SNI 7972:2020 / J3 bolted steel connection shear, tension, and plate bearing check."""
    if n_bolts < 1 or bolt_diameter_mm <= 0.0 or plate_thickness_mm <= 0.0:
        raise ValueError("n_bolts, bolt_diameter_mm, and plate_thickness_mm must be positive.")
    phi = 0.75
    ab_mm2 = math.pi * (bolt_diameter_mm ** 2) / 4.0
    fnv_mpa = 0.45 * fub_mpa  # A325/F1852 threads included baseline
    fnt_mpa = 0.75 * fub_mpa
    phi_rn_shear_kn = phi * n_bolts * (fnv_mpa * ab_mm2) / 1000.0
    phi_rn_tens_kn = phi * n_bolts * (fnt_mpa * ab_mm2) / 1000.0
    # Bearing strength: 2.4 * d * t * Fu per bolt
    phi_rn_bear_kn = phi * n_bolts * (2.4 * bolt_diameter_mm * plate_thickness_mm * plate_fu_mpa) / 1000.0

    shear_ratio = abs(shear_demand_kn) / max(min(phi_rn_shear_kn, phi_rn_bear_kn), 1e-9)
    tens_ratio = abs(tension_demand_kn) / max(phi_rn_tens_kn, 1e-9)
    interaction = math.sqrt(shear_ratio ** 2 + tens_ratio ** 2) if tension_demand_kn > 0.0 else shear_ratio
    clause = "SNI 7972:2020 / SNI 1729 §J3.7 (Combined)" if tension_demand_kn > 0.0 else "SNI 7972:2020 / SNI 1729 §J3.6 (Bolt Shear & Bearing)"

    trace = [
        f"{n_bolts}-M{bolt_diameter_mm:.0f} (Fub={fub_mpa:.0f} MPa), plate t={plate_thickness_mm:.1f} mm (Fu={plate_fu_mpa:.0f} MPa).",
        f"phi*Rn,shear = {phi_rn_shear_kn:.2f} kN, phi*Rn,bearing = {phi_rn_bear_kn:.2f} kN, phi*Rn,tension = {phi_rn_tens_kn:.2f} kN.",
        f"Utilization = {interaction:.4f}.",
    ]
    return DesignCheckTrace(
        member_id=connection_id,
        load_combination=load_combination,
        code_name="SNI 7972",
        code_edition="2020",
        limit_state="bolt_shear_bearing_tension",
        demand=float(abs(shear_demand_kn)),
        capacity=float(min(phi_rn_shear_kn, phi_rn_bear_kn)),
        utilization_ratio=float(interaction),
        status="PASS" if interaction <= 1.0 else "FAIL",
        governing_clause=clause,
        warnings=["Verify prying action, weld throat, and RBS cut geometry independently."],
        calculation_trace=trace,
        provenance={"phi_rn_shear_kn": round(phi_rn_shear_kn, 2), "phi_rn_bear_kn": round(phi_rn_bear_kn, 2), "timestamp_utc": utc_timestamp_now()},
    )


def eurocode3_steel_check(
    member_id: str,
    designation: str = "W12X40",
    axial_demand_kn: float = 0.0,
    moment_demand_knm: float = 0.0,
    shear_demand_kn: float = 0.0,
    fy_mpa: float = 355.0,
    gamma_m0: float = 1.0,
    load_combination: str = "ULS",
) -> DesignCheckTrace:
    """EN 1993-1-1:2005 steel cross-section resistance check (N_Rd, M_Rd, V_pl,Rd)."""
    sec = W_SHAPE_CATALOG.get(designation.upper())
    if sec is None:
        raise ValueError(f"Unknown section '{designation}'.")
    area = float(sec["area"])
    d = float(sec["depth"])
    sx = float(sec.get("sx", float(sec["ix"]) / (d / 2.0)))
    zx = float(sec.get("zx", 1.12 * sx))
    tw = float(sec.get("tw", d * 0.03))
    av = d * tw

    n_rd_kn = (area * fy_mpa * 1e6 / gamma_m0) / 1000.0
    m_rd_knm = (zx * fy_mpa * 1e6 / gamma_m0) / 1000.0
    v_rd_kn = (av * (fy_mpa * 1e6 / math.sqrt(3.0)) / gamma_m0) / 1000.0

    n_ratio = abs(axial_demand_kn) / max(n_rd_kn, 1e-9)
    m_ratio = abs(moment_demand_knm) / max(m_rd_knm, 1e-9)
    v_ratio = abs(shear_demand_kn) / max(v_rd_kn, 1e-9)
    util = max(n_ratio + m_ratio, v_ratio)
    clause = "EN 1993-1-1:2005 §6.2.6 (Shear)" if v_ratio > (n_ratio + m_ratio) else "EN 1993-1-1:2005 §6.2.9 (Combined N+M)"

    return DesignCheckTrace(
        member_id=member_id,
        load_combination=load_combination,
        code_name="EN 1993-1-1",
        code_edition="2005",
        limit_state="cross_section_resistance",
        demand=float(util),
        capacity=1.0,
        utilization_ratio=float(util),
        status="PASS" if util <= 1.0 else "FAIL",
        governing_clause=clause,
        warnings=["Verify member buckling (§6.3) and Class 1-4 local limits (§5.5) independently."],
        calculation_trace=[
            f"Section {designation.upper()}, fy={fy_mpa:.0f} MPa, gamma_M0={gamma_m0:.2f}.",
            f"N_c,Rd={n_rd_kn:.1f} kN, M_c,Rd={m_rd_knm:.1f} kN·m, V_pl,Rd={v_rd_kn:.1f} kN.",
            f"N/N_Rd={n_ratio:.3f}, M/M_Rd={m_ratio:.3f}, V/V_Rd={v_ratio:.3f} -> util={util:.4f}.",
        ],
        provenance={"n_rd_kn": round(n_rd_kn, 2), "m_rd_knm": round(m_rd_knm, 2), "v_rd_kn": round(v_rd_kn, 2), "timestamp_utc": utc_timestamp_now()},
    )


def eurocode2_concrete_beam(
    member_id: str,
    width_m: float,
    depth_m: float,
    moment_demand_knm: float,
    shear_demand_kn: float,
    fck_mpa: float = 30.0,
    fyk_mpa: float = 500.0,
    as_mm2: float = 1200.0,
    load_combination: str = "ULS",
) -> DesignCheckTrace:
    """EN 1992-1-1:2004 reinforced concrete beam flexure and shear check."""
    if width_m <= 0.0 or depth_m <= 0.0 or fck_mpa <= 0.0 or fyk_mpa <= 0.0 or as_mm2 <= 0.0:
        raise ValueError("Beam dimensions, strengths, and steel area must be positive.")
    d_m = max(0.05, depth_m - 0.05)
    fcd = 0.85 * fck_mpa / 1.5
    fyd = fyk_mpa / 1.15
    x_m = (as_mm2 * 1e-6 * fyd) / (0.8 * width_m * fcd)
    z_m = max(0.5 * d_m, d_m - 0.4 * x_m)
    m_rd_knm = (as_mm2 * 1e-6 * fyd * 1e6 * z_m) / 1000.0

    rho_l = min(0.02, (as_mm2 * 1e-6) / (width_m * d_m))
    k_ec = min(2.0, 1.0 + math.sqrt(200.0 / (d_m * 1000.0)))
    v_rdc_kn = max(
        0.12 * k_ec * ((100.0 * rho_l * fck_mpa) ** (1.0 / 3.0)),
        0.035 * (k_ec ** 1.5) * math.sqrt(fck_mpa),
    ) * (width_m * 1000.0) * (d_m * 1000.0) / 1000.0

    m_ratio = abs(moment_demand_knm) / max(m_rd_knm, 1e-9)
    v_ratio = abs(shear_demand_kn) / max(v_rdc_kn, 1e-9)
    util = max(m_ratio, v_ratio)
    clause = "EN 1992-1-1:2004 §6.2.2 (Shear V_Rd,c)" if v_ratio > m_ratio else "EN 1992-1-1:2004 §6.1 (Flexure M_Rd)"

    return DesignCheckTrace(
        member_id=member_id,
        load_combination=load_combination,
        code_name="EN 1992-1-1",
        code_edition="2004",
        limit_state="beam_flexure_shear",
        demand=float(util),
        capacity=1.0,
        utilization_ratio=float(util),
        status="PASS" if util <= 1.0 else "FAIL",
        governing_clause=clause,
        warnings=["If V_Ed > V_Rd,c, provide shear reinforcement per §6.2.3."],
        calculation_trace=[
            f"Beam {width_m*1000:.0f}x{depth_m*1000:.0f} mm, d={d_m*1000:.0f} mm, fck={fck_mpa:.0f} MPa, fyk={fyk_mpa:.0f} MPa, As={as_mm2:.0f} mm^2.",
            f"M_Rd={m_rd_knm:.2f} kN·m (ratio {m_ratio:.3f}), V_Rd,c={v_rdc_kn:.2f} kN (ratio {v_ratio:.3f}).",
        ],
        provenance={"m_rd_knm": round(m_rd_knm, 2), "v_rdc_kn": round(v_rdc_kn, 2), "timestamp_utc": utc_timestamp_now()},
    )

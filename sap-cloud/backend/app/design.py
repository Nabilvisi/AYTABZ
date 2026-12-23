from __future__ import annotations

import math

from pydantic import BaseModel, ConfigDict, Field

from .fea_kernel import W_SHAPE_CATALOG


class SteelCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    member_id: str
    axial_demand: float
    moment_demand: float
    capacity: float
    ratio: float
    status: str


class ConcreteCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    member_id: str
    required_flexural_steel: float
    shear_stirrups_spacing: float
    biaxial_ratio: float
    status: str
    flexure_ratio: float = 0.0
    shear_ratio: float = 0.0
    phi_mn: float = 0.0
    phi_vn: float = 0.0
    notes: list[str] = Field(default_factory=list)


AISC_W_SHAPES = W_SHAPE_CATALOG


def aisc_slenderness(length: float, radius_of_gyration: float) -> float:
    if radius_of_gyration <= 0:
        raise ValueError("radius_of_gyration must be positive")
    return length / radius_of_gyration


def check_steel_member(
    member_id: str,
    axial_demand: float,
    moment_demand: float,
    designation: str = "W12X40",
    fy_mpa: float = 345.0,
) -> SteelCheckResult:
    section = AISC_W_SHAPES.get(designation.upper())
    if section is None:
        raise ValueError(f"Unknown AISC section '{designation}'")
    capacity = section["area"] * fy_mpa * 1e6
    moment_capacity = fy_mpa * 1e6 * section["ix"] / (section["depth"] / 2)
    axial_ratio = abs(axial_demand) / capacity
    moment_ratio = abs(moment_demand) / moment_capacity
    ratio = axial_ratio + moment_ratio
    return SteelCheckResult(
        member_id=member_id,
        axial_demand=axial_demand,
        moment_demand=moment_demand,
        capacity=capacity,
        ratio=ratio,
        status="PASS" if ratio <= 1.0 else "FAIL",
    )


def optimize_steel_section(
    axial_demand: float,
    moment_demand: float,
    fy_mpa: float = 345.0,
) -> str:
    failing = [
        designation
        for designation in AISC_W_SHAPES
        if check_steel_member(
            "candidate",
            axial_demand,
            moment_demand,
            designation,
            fy_mpa,
        ).status == "PASS"
    ]
    if not failing:
        return max(AISC_W_SHAPES, key=lambda item: AISC_W_SHAPES[item]["area"])
    return min(failing, key=lambda item: AISC_W_SHAPES[item]["weight"])


def design_reinforced_concrete(
    member_id: str,
    width: float,
    depth: float,
    factored_moment: float,
    factored_shear: float,
    fy_mpa: float = 420.0,
    fc_mpa: float = 28.0,
) -> ConcreteCheckResult:
    if width <= 0 or depth <= 0:
        raise ValueError("width and depth must be positive")
    if fy_mpa <= 0 or fc_mpa <= 0:
        raise ValueError("fy_mpa and fc_mpa must be positive")

    notes: list[str] = []
    inadequate = False

    b = width
    d = 0.9 * depth
    fc = fc_mpa
    fy = fy_mpa
    mu = abs(factored_moment)
    vu = abs(factored_shear)

    if fc <= 28.0:
        beta1 = 0.85
    else:
        beta1 = max(0.65, 0.85 - 0.05 * (fc - 28.0) / 7.0)

    # Flexure (ACI 318-19 singly reinforced rectangular section, phi = 0.90)
    phi_f = 0.90
    c_max = 0.375 * d  # Tension-controlled limit (eps_t = 0.005)
    a_max = beta1 * c_max
    phi_mn_max = phi_f * 0.85 * fc * 1e6 * a_max * b * (d - 0.5 * a_max)
    as_max = 0.85 * fc * a_max * b / fy

    rn_mpa = mu / max(1e-12, phi_f * b * d * d) / 1e6
    disc_term = 2.0 * rn_mpa / (0.85 * fc)
    if disc_term >= 1.0:
        inadequate = True
        as_req = as_max
        notes.append("Flexural section inadequate (2Rn / 0.85f'c >= 1.0); increase section size or add compression steel.")
    else:
        rho = (0.85 * fc / fy) * (1.0 - math.sqrt(1.0 - disc_term))
        as_req = rho * b * d

    as_min = max(0.25 * math.sqrt(fc) / fy, 1.4 / fy) * b * d
    required_steel = max(as_req, as_min)
    if as_req < as_min:
        notes.append("Minimum flexural steel (As,min) governs.")
    flexure_ratio = mu / max(1e-12, phi_mn_max)
    if flexure_ratio > 1.0:
        inadequate = True
        notes.append("Flexural demand exceeds tension-controlled capacity (phi*Mn,max).")

    # Shear (ACI 318-19 simplified Vc, phi = 0.75, 2-leg Ø10 stirrups Av = 157 mm²)
    phi_v = 0.75
    vc = 0.17 * math.sqrt(fc) * 1e6 * b * d
    av = 1.57e-4
    vs_provided = 0.0
    if vu <= 0.5 * phi_v * vc:
        spacing = 0.0
        notes.append("No shear stirrups required (Vu <= phi*Vc/2).")
    else:
        vs = max(0.0, vu / phi_v - vc)
        if vs > 0.66 * math.sqrt(fc) * 1e6 * b * d:
            inadequate = True
            notes.append("Shear exceeds ACI maximum limit (Vs > 0.66*sqrt(f'c)*b*d); enlarge section.")
        if vs > 0.33 * math.sqrt(fc) * 1e6 * b * d:
            s_geom_max = min(d / 4.0, 0.30)
        else:
            s_geom_max = min(d / 2.0, 0.60)
        s_min_steel = min(
            av * fy / max(1e-12, 0.062 * math.sqrt(fc) * b),
            av * fy / max(1e-12, 0.35 * b),
        )
        s_cap = min(s_geom_max, s_min_steel)
        if vs > 0.0:
            s_req = av * fy * 1e6 * d / vs
            spacing = min(s_req, s_cap)
        else:
            spacing = s_cap
        vs_provided = av * fy * 1e6 * d / spacing if spacing > 0.0 else 0.0

    phi_vn = phi_v * (vc + vs_provided)
    shear_ratio = vu / max(phi_vn, phi_v * vc, 1e-12)
    biaxial_ratio = max(flexure_ratio, shear_ratio)
    status = "PASS" if (biaxial_ratio <= 1.0 and not inadequate) else "FAIL"

    return ConcreteCheckResult(
        member_id=member_id,
        required_flexural_steel=float(required_steel),
        shear_stirrups_spacing=float(spacing),
        biaxial_ratio=float(biaxial_ratio),
        status=status,
        flexure_ratio=float(flexure_ratio),
        shear_ratio=float(shear_ratio),
        phi_mn=float(phi_mn_max),
        phi_vn=float(phi_vn),
        notes=notes,
    )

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
    axial_ratio: float = 0.0
    moment_ratio: float = 0.0
    shear_ratio: float = 0.0
    governing_equation: str = "H1-1b"
    phi_pn: float = 0.0
    phi_mn: float = 0.0
    phi_vn: float = 0.0
    phi_pn_y: float = 0.0
    phi_mn_y: float = 0.0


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


class ConcreteColumnPoint(BaseModel):
    axial_capacity: float
    moment_capacity: float
    phi: float
    eps_t: float


class ConcreteColumnResult(BaseModel):
    member_id: str
    interaction_ratio: float
    status: str
    phi_curve: list[ConcreteColumnPoint]
    phi_mn_max: float
    phi_pn_max: float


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
    moment_demand_y: float = 0.0,
    shear_demand: float = 0.0,
    length_m: float | None = None,
    k_factor: float = 1.0,
    lb_m: float | None = None,
    cb: float = 1.0,
) -> SteelCheckResult:
    section = AISC_W_SHAPES.get(designation.upper())
    if section is None:
        raise ValueError(f"Unknown AISC section '{designation}'")
    area = float(section["area"])
    ix = float(section["ix"])
    iy = float(section["iy"])
    d = float(section["depth"])
    E = 200.0e9
    fy = fy_mpa * 1e6

    phi_c, phi_t, phi_b, phi_v = 0.90, 0.90, 0.90, 0.90
    phi_pn = phi_c * fy * area
    phi_mn = phi_b * fy * ix / (d / 2.0)
    phi_mn_y = phi_b * fy * iy / (d / 2.0)
    axial_type = "compression"
    if length_m is not None and length_m > 0:
        rx = math.sqrt(ix / area)
        ry = math.sqrt(iy / area)
        r = min(rx, ry)
        slenderness = max(k_factor * length_m / r, 0.0)
        sl_transition = 4.71 * math.sqrt(E / fy)
        if slenderness <= sl_transition:
            fcr = (0.658 ** (fy / (math.pi ** 2 * E / (slenderness ** 2)))) * fy
        else:
            fe = math.pi ** 2 * E / (slenderness ** 2)
            fcr = 0.877 * fe
        pn = fcr * area
        phi_pn = phi_c * pn
        phi_mn = phi_b * (section.get("zx", 1.12 * ix / (d / 2.0)) * fy)

    pr = abs(axial_demand)
    if pr <= 0:
        axial_type = "tension"
        phi_pn = phi_t * fy * area

    # Chapter F lateral-torsional buckling (closed-form AISC 360-16 baseline)
    if lb_m is not None and lb_m > 0:
        sx = ix / (d / 2.0)
        mp = fy * float(section.get("zx", 1.12 * sx))
        lp = 1.76 * math.sqrt(ix / area) * math.sqrt(E / fy)
        lr = 1.95 * math.sqrt(section.get("j", 1e-6) * E / (2.0 * 0.3 * fy)) * (
            1.0 + math.sqrt(1.0 + 6.76 * (0.3 * fy * sx / (E * section.get("j", 1e-6))) ** 2)
        )
        if lb_m <= lp:
            mn = mp
        elif lb_m >= lr:
            mn = min(mp, 0.7 * fy * sx)
        else:
            mn = mp - (mp - 0.7 * fy * sx) * ((lb_m - lp) / (lr - lp))
        mn = min(mp, max(0.0, cb * mn))
        phi_mn = phi_b * mn

    prc = phi_pn
    mrx = abs(moment_demand)
    mry = abs(moment_demand_y)
    mcx = max(phi_mn, 1e-12)
    mcy = max(phi_mn_y, 1e-12)
    moment_ratio = max(mrx / mcx, mry / mcy)
    axial_ratio = pr / prc if prc > 0 else 1.0

    if pr / prc >= 0.2:
        interaction = pr / prc + (8.0 / 9.0) * (mrx / mcx + mry / mcy)
        governing_equation = "H1-1a"
    else:
        interaction = pr / (2.0 * prc) + (mrx / mcx + mry / mcy)
        governing_equation = "H1-1b"

    tw = float(section.get("tw", d * 0.008))
    aw = d * tw
    phi_vn = phi_v * 0.6 * fy * aw
    shear_ratio = abs(shear_demand) / max(phi_vn, 1e-12)
    ratio = max(interaction, shear_ratio)
    capacity = area * fy
    return SteelCheckResult(
        member_id=member_id,
        axial_demand=axial_demand,
        moment_demand=moment_demand,
        capacity=capacity,
        ratio=ratio,
        status="PASS" if ratio <= 1.0 else "FAIL",
        axial_ratio=axial_ratio,
        moment_ratio=moment_ratio,
        shear_ratio=shear_ratio,
        governing_equation=governing_equation,
        phi_pn=phi_pn,
        phi_mn=phi_mn,
        phi_vn=phi_vn,
        phi_pn_y=phi_pn,
        phi_mn_y=phi_mn_y,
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
        notes.append(
            "Doubly-reinforced handling recommended: 2Rn / (0.85 f'c) >= 1.0; "
            "add compression steel and increase tension steel rather than increasing section alone."
        )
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


def design_concrete_column(
    member_id: str,
    width: float,
    depth: float,
    axial_demand: float,
    moment_demand: float,
    fy_mpa: float = 420.0,
    fc_mpa: float = 28.0,
    reinforcement_ratio: float = 0.02,
) -> ConcreteColumnResult:
    if width <= 0 or depth <= 0:
        raise ValueError("width and depth must be positive")
    if fy_mpa <= 0 or fc_mpa <= 0:
        raise ValueError("fy_mpa and fc_mpa must be positive")

    b, h = width, depth
    ag = b * h
    fc = fc_mpa * 1e6
    fy = fy_mpa * 1e6
    rho = min(0.08, max(0.01, reinforcement_ratio))
    ast = rho * ag
    beta1 = 0.85 if fc_mpa <= 28.0 else max(0.65, 0.85 - 0.05 * (fc_mpa - 28.0) / 7.0)

    curve: list[ConcreteColumnPoint] = []
    eps_t_values = [0.005, 0.002, 0.001, 0.0005]
    capacities: list[tuple[float, float, float]] = []
    for eps_t in eps_t_values:
        phi = 0.90 if eps_t >= 0.005 else 0.65 + (eps_t - 0.001) * (0.25 / 0.004) if eps_t > 0.001 else 0.65
        phi = min(0.90, max(0.65, phi))
        c = 0.003 * h / max(0.003 + eps_t, 1e-6)
        a = beta1 * c
        pn_concrete = 0.85 * fc * b * max(0.0, h - a)
        pn_steel = ast * fy
        pn = pn_concrete + pn_steel
        mn = 0.85 * fc * b * a * (h / 2.0 - a / 2.0) + ast * fy * (h / 2.0 - 0.1 * h)
        phi_pn = phi * pn
        phi_mn = phi * mn
        capacities.append((phi_pn, phi_mn, phi))
        curve.append(ConcreteColumnPoint(
            axial_capacity=float(phi_pn),
            moment_capacity=float(phi_mn),
            phi=float(phi),
            eps_t=float(eps_t),
        ))

    phi_pn_max = 0.80 * (0.85 * fc * (ag - ast) + ast * fy)
    phi_mn_max = max(point.moment_capacity for point in curve)
    pr = abs(axial_demand)
    mr = abs(moment_demand)
    if pr / max(phi_pn_max, 1e-12) >= 0.2:
        ratio = pr / max(phi_pn_max, 1e-12) + mr / max(phi_mn_max, 1e-12)
    else:
        ratio = pr / (2.0 * max(phi_pn_max, 1e-12)) + mr / max(phi_mn_max, 1e-12)

    return ConcreteColumnResult(
        member_id=member_id,
        interaction_ratio=float(ratio),
        status="PASS" if ratio <= 1.0 else "FAIL",
        phi_curve=curve,
        phi_mn_max=float(phi_mn_max),
        phi_pn_max=float(phi_pn_max),
    )

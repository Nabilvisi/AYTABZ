from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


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


AISC_W_SHAPES = {
    "W8X24": {"area": 0.00455, "depth": 0.207, "ix": 1.89e-5, "weight": 356.0},
    "W10X33": {"area": 0.00626, "depth": 0.247, "ix": 4.02e-5, "weight": 484.0},
    "W12X40": {"area": 0.00758, "depth": 0.310, "ix": 7.41e-5, "weight": 587.0},
}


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
    effective_depth = 0.9 * depth
    flexure_capacity_factor = 0.85 * fc_mpa * 1e6 * width * effective_depth**2
    required_steel = abs(factored_moment) / max(0.001, 0.9 * fy_mpa * 1e6 * effective_depth)
    vc = 0.17 * (fc_mpa * 1e6) ** 0.5 * width * effective_depth
    spacing = 0.0
    if abs(factored_shear) > vc:
        spacing = 0.9 * effective_depth
    axial_proxy = abs(factored_moment) / max(0.001, flexure_capacity_factor)
    biaxial_ratio = axial_proxy
    return ConcreteCheckResult(
        member_id=member_id,
        required_flexural_steel=required_steel,
        shear_stirrups_spacing=spacing,
        biaxial_ratio=biaxial_ratio,
        status="PASS" if biaxial_ratio <= 1.0 else "FAIL",
    )

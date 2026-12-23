from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Discriminator, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        strict=True,
    )


UnitSystem = Literal[
    "SI",
    "kN_m_C",
    "kip_ft_F",
    "kip_in_F",
    "Tonf_m_C",
]

Point3D = list[float]


class Restraint(StrictModel):
    id: str = Field(min_length=1)
    fixed: list[bool] = Field(min_length=6, max_length=6)


class Spring(StrictModel):
    id: str = Field(min_length=1)
    stiffness: list[float] = Field(
        default_factory=lambda: [0.0] * 6,
        min_length=6,
        max_length=6,
    )


class RigidDiaphragm(StrictModel):
    id: str = Field(min_length=1)
    master_joint_id: str = Field(min_length=1)
    joint_ids: list[str] = Field(min_length=2)
    normal_axis: Literal["X", "Y", "Z"] = "Z"


class Joint(StrictModel):
    id: str = Field(min_length=1)
    position: Point3D = Field(min_length=3, max_length=3)
    restraint_id: str | None = None
    spring_id: str | None = None
    diaphragm_id: str | None = None
    mass: list[float] | None = Field(default=None, min_length=3, max_length=3)


class Material(StrictModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    type: Literal["steel", "concrete", "aluminum", "timber", "other"] = "other"
    elastic_modulus: float = Field(gt=0)
    shear_modulus: float = Field(gt=0)
    poisson_ratio: float = Field(ge=0, lt=0.5)
    density: float = Field(ge=0)
    thermal_expansion: float = Field(ge=0, default=0.0)


class IShapeSection(StrictModel):
    kind: Literal["i_shape"] = "i_shape"
    id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    depth: float = Field(gt=0)
    width: float = Field(gt=0)
    web_thickness: float = Field(gt=0)
    flange_thickness: float = Field(gt=0)


class WShapeSection(StrictModel):
    kind: Literal["w_shape"] = "w_shape"
    id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    designation: str = Field(min_length=1)


class RectangularSection(StrictModel):
    kind: Literal["rectangular"] = "rectangular"
    id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    width: float = Field(gt=0)
    height: float = Field(gt=0)


class CircularSection(StrictModel):
    kind: Literal["circular"] = "circular"
    id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    diameter: float = Field(gt=0)


FrameSection = Annotated[
    IShapeSection | WShapeSection | RectangularSection | CircularSection,
    Discriminator("kind"),
]


class AreaSection(StrictModel):
    id: str = Field(min_length=1)
    material_id: str = Field(min_length=1)
    thickness: float = Field(gt=0)
    type: Literal["shell", "membrane", "plate"] = "shell"


class Frame(StrictModel):
    id: str = Field(min_length=1)
    joint_i_id: str = Field(min_length=1)
    joint_j_id: str = Field(min_length=1)
    section_id: str = Field(min_length=1)
    releases_i: list[bool] = Field(
        default_factory=lambda: [False] * 6,
        min_length=6,
        max_length=6,
    )
    releases_j: list[bool] = Field(
        default_factory=lambda: [False] * 6,
        min_length=6,
        max_length=6,
    )
    offset_i: Point3D = Field(default_factory=lambda: [0.0, 0.0, 0.0], min_length=3, max_length=3)
    offset_j: Point3D = Field(default_factory=lambda: [0.0, 0.0, 0.0], min_length=3, max_length=3)
    formulation: Literal["euler_bernoulli", "timoshenko"] = "euler_bernoulli"


class Area(StrictModel):
    id: str = Field(min_length=1)
    joint_ids: list[str] = Field(min_length=3, max_length=4)
    section_id: str = Field(min_length=1)


class LoadPattern(StrictModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    type: Literal["DEAD", "LIVE", "WIND", "SEISMIC", "TEMPERATURE", "OTHER"] = "OTHER"
    self_weight_multiplier: float = 0.0


class LoadCase(StrictModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    type: Literal["linear_static", "modal", "response_spectrum", "time_history"] = "linear_static"
    load_patterns: dict[str, float] = Field(default_factory=dict)


class LoadCombination(StrictModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    type: Literal["strength", "serviceability", "admissible"] = "strength"
    factors: dict[str, float] = Field(default_factory=dict)


class FrameLoad(StrictModel):
    id: str = Field(min_length=1)
    frame_id: str = Field(min_length=1)
    pattern_id: str = Field(min_length=1)
    type: Literal["point", "distributed", "temperature"] = "distributed"
    direction: Literal["P", "V2", "V3", "T", "M2", "M3", "TEMP"] = "P"
    relative_positions: list[float] = Field(default_factory=list)
    values: list[float] = Field(default_factory=list)


class AreaLoad(StrictModel):
    id: str = Field(min_length=1)
    area_id: str = Field(min_length=1)
    pattern_id: str = Field(min_length=1)
    type: Literal["uniform", "temperature"] = "uniform"
    direction: Literal["FZ", "TEMP"] = "FZ"
    value: float = 0.0


class JointLoad(StrictModel):
    id: str = Field(min_length=1)
    joint_id: str = Field(min_length=1)
    pattern_id: str = Field(min_length=1)
    # Global force/moment components: [FX, FY, FZ, MX, MY, MZ] in canonical SI (N, N·m)
    values: list[float] = Field(
        default_factory=lambda: [0.0] * 6,
        min_length=6,
        max_length=6,
    )


class StructuralModel(StrictModel):
    version: str = "1.0"
    name: str = Field(min_length=1)
    units: UnitSystem = "SI"
    materials: list[Material] = Field(default_factory=list)
    frame_sections: list[FrameSection] = Field(default_factory=list)
    area_sections: list[AreaSection] = Field(default_factory=list)
    restraints: list[Restraint] = Field(default_factory=list)
    springs: list[Spring] = Field(default_factory=list)
    diaphragms: list[RigidDiaphragm] = Field(default_factory=list)
    joints: list[Joint] = Field(default_factory=list)
    frames: list[Frame] = Field(default_factory=list)
    areas: list[Area] = Field(default_factory=list)
    load_patterns: list[LoadPattern] = Field(default_factory=list)
    load_cases: list[LoadCase] = Field(default_factory=list)
    combinations: list[LoadCombination] = Field(default_factory=list)
    frame_loads: list[FrameLoad] = Field(default_factory=list)
    area_loads: list[AreaLoad] = Field(default_factory=list)
    joint_loads: list[JointLoad] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_references_and_unique_ids(self) -> "StructuralModel":
        collections = (
            "materials",
            "frame_sections",
            "area_sections",
            "restraints",
            "springs",
            "diaphragms",
            "joints",
            "frames",
            "areas",
            "load_patterns",
            "load_cases",
            "combinations",
            "frame_loads",
            "area_loads",
            "joint_loads",
        )
        for collection_name in collections:
            items = getattr(self, collection_name)
            ids = [item.id for item in items]
            duplicate_ids = {item_id for item_id in ids if ids.count(item_id) > 1}
            if duplicate_ids:
                raise ValueError(
                    f"Duplicate IDs in {collection_name}: {sorted(duplicate_ids)}"
                )

        material_ids = {item.id for item in self.materials}
        frame_section_ids = {item.id for item in self.frame_sections}
        area_section_ids = {item.id for item in self.area_sections}
        restraint_ids = {item.id for item in self.restraints}
        spring_ids = {item.id for item in self.springs}
        diaphragm_ids = {item.id for item in self.diaphragms}
        joint_ids = {item.id for item in self.joints}
        frame_ids = {item.id for item in self.frames}
        area_ids = {item.id for item in self.areas}
        pattern_ids = {item.id for item in self.load_patterns}
        case_ids = {item.id for item in self.load_cases}
        combination_ids = {item.id for item in self.combinations}

        for section in self.frame_sections:
            if section.material_id not in material_ids:
                raise ValueError(f"Unknown material_id '{section.material_id}'")
        for section in self.area_sections:
            if section.material_id not in material_ids:
                raise ValueError(f"Unknown material_id '{section.material_id}'")

        for joint in self.joints:
            if joint.restraint_id is not None and joint.restraint_id not in restraint_ids:
                raise ValueError(f"Unknown restraint_id '{joint.restraint_id}'")
            if joint.spring_id is not None and joint.spring_id not in spring_ids:
                raise ValueError(f"Unknown spring_id '{joint.spring_id}'")
            if joint.diaphragm_id is not None and joint.diaphragm_id not in diaphragm_ids:
                raise ValueError(f"Unknown diaphragm_id '{joint.diaphragm_id}'")

        for diaphragm in self.diaphragms:
            if diaphragm.master_joint_id not in joint_ids:
                raise ValueError(
                    f"Unknown master_joint_id '{diaphragm.master_joint_id}'"
                )
            unknown_joint_ids = set(diaphragm.joint_ids) - joint_ids
            if unknown_joint_ids:
                raise ValueError(
                    f"Unknown diaphragm joint_ids: {sorted(unknown_joint_ids)}"
                )

        for frame in self.frames:
            if frame.joint_i_id not in joint_ids:
                raise ValueError(f"Unknown joint_i_id '{frame.joint_i_id}'")
            if frame.joint_j_id not in joint_ids:
                raise ValueError(f"Unknown joint_j_id '{frame.joint_j_id}'")
            if frame.section_id not in frame_section_ids:
                raise ValueError(f"Unknown frame section_id '{frame.section_id}'")

        for area in self.areas:
            unknown_joint_ids = set(area.joint_ids) - joint_ids
            if unknown_joint_ids:
                raise ValueError(f"Unknown area joint_ids: {sorted(unknown_joint_ids)}")
            if area.section_id not in area_section_ids:
                raise ValueError(f"Unknown area section_id '{area.section_id}'")

        for case in self.load_cases:
            unknown_patterns = set(case.load_patterns) - pattern_ids
            if unknown_patterns:
                raise ValueError(
                    f"Unknown load patterns in case '{case.id}': {sorted(unknown_patterns)}"
                )

        for combination in self.combinations:
            unknown_cases = set(combination.factors) - case_ids
            if unknown_cases:
                raise ValueError(
                    f"Unknown load cases in combination '{combination.id}': "
                    f"{sorted(unknown_cases)}"
                )

        for load in self.frame_loads:
            if load.frame_id not in frame_ids:
                raise ValueError(f"Unknown frame_id '{load.frame_id}'")
            if load.pattern_id not in pattern_ids:
                raise ValueError(f"Unknown pattern_id '{load.pattern_id}'")

        for load in self.area_loads:
            if load.area_id not in area_ids:
                raise ValueError(f"Unknown area_id '{load.area_id}'")
            if load.pattern_id not in pattern_ids:
                raise ValueError(f"Unknown pattern_id '{load.pattern_id}'")

        for load in self.joint_loads:
            if load.joint_id not in joint_ids:
                raise ValueError(f"Unknown joint_id '{load.joint_id}'")
            if load.pattern_id not in pattern_ids:
                raise ValueError(f"Unknown pattern_id '{load.pattern_id}'")

        if len(frame_ids) != len(self.frames):
            raise ValueError("Frame IDs must be unique")
        if len(area_ids) != len(self.areas):
            raise ValueError("Area IDs must be unique")
        if len(combination_ids) != len(self.combinations):
            raise ValueError("Combination IDs must be unique")
        return self

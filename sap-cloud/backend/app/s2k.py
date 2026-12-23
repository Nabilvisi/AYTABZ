import shlex
from pathlib import Path
from typing import Iterable

from sap_cloud_shared import (
    Area,
    AreaLoad,
    AreaSection,
    CircularSection,
    Frame,
    FrameLoad,
    IShapeSection,
    Joint,
    JointLoad,
    LoadCase,
    LoadCombination,
    LoadPattern,
    Material,
    RectangularSection,
    Restraint,
    StructuralModel,
    WShapeSection,
)
from sap_cloud_shared.unit_conversion import convert


CORE_TABLES = {
    "PROGRAM CONTROL",
    "JOINT COORDINATES",
    "MATERIAL PROPERTIES",
    "FRAME SECTION PROPERTIES",
    "CONNECTIVITY - FRAME",
    "CONNECTIVITY - AREA",
    "JOINT RESTRAINT ASSIGNMENTS",
    "LOAD PATTERN DEFINITIONS",
    "LOAD CASE DEFINITIONS",
    "FRAME LOADS",
    "JOINT LOADS - FORCE",
    "COMBINATION DEFINITIONS",
    "AREA LOADS",
}


def _clean_name(line: str) -> str:
    line = line.strip()
    if line.upper().startswith("TABLE"):
        line = line.split(":", 1)[1].strip() if ":" in line else line[5:].strip()
    elif line.startswith("$"):
        line = line[1:].strip()
    return line.strip().strip('"').strip("'").upper()


def parse_tables(text: str) -> dict[str, list[list[str]]]:
    tables: dict[str, list[list[str]]] = {}
    current: str | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("!", "#")):
            continue
        candidate = _clean_name(line)
        if candidate in CORE_TABLES:
            current = candidate
            tables.setdefault(current, [])
            continue
        if line.startswith(("TABLE ", "TABLE:", "$")):
            current = None
            continue
        if current is not None:
            try:
                fields = shlex.split(line, posix=False)
            except ValueError:
                fields = line.split()
            fields = [field.strip().strip('"').strip("'").strip(",") for field in fields]
            if fields:
                tables[current].append(fields)
    return tables


def _first(rows: list[list[str]], index: int, default: str = "") -> str:
    if not rows:
        return default
    return rows[0][index] if len(rows[0]) > index else default


def _unit_from_program(rows: list[list[str]]) -> str:
    aliases = {
        "SI": "SI",
        "KN_M_C": "kN_m_C",
        "KN-M-C": "kN_m_C",
        "KN_M_C": "kN_m_C",
        "KIP_FT_F": "kip_ft_F",
        "KIP-IN-F": "kip_in_F",
        "KIP_IN_F": "kip_in_F",
        "TONF_M_C": "Tonf_m_C",
    }
    for row in rows:
        if len(row) >= 2:
            key = row[0].upper().replace(" ", "_")
            value = row[1].upper().replace("-", "_").replace(" ", "_")
            if key in ("UNITS", "UNITSYSTEM", "UNIT_SYSTEM"):
                return aliases.get(value, "SI")
    return "SI"


def _name_from_program(rows: list[list[str]], default: str = "Imported S2K Model") -> str:
    for row in rows:
        if len(row) >= 2 and row[0].upper().replace(" ", "_") in ("NAME", "MODELNAME", "MODEL_NAME"):
            return " ".join(row[1:])
    return default


def _float(row: list[str], index: int, default: float = 0.0) -> float:
    if len(row) <= index:
        return default
    return float(row[index].replace(",", ""))


def parse_s2k(text: str) -> StructuralModel:
    tables = parse_tables(text)
    unit_system = _unit_from_program(tables.get("PROGRAM CONTROL", []))

    joints: list[Joint] = []
    for row in tables.get("JOINT COORDINATES", []):
        if len(row) < 4:
            continue
        if row[0].upper() in ("JOINT", "JOINTID", "ID"):
            continue
        offset = 1 if len(row) >= 6 and row[1].upper() in ("GLOBAL", "LOCAL") else 0
        x_index = 3 if offset == 1 else 2
        x = convert(_float(row, x_index), "length", unit_system, "SI")
        y = convert(_float(row, x_index + 1), "length", unit_system, "SI")
        z = convert(_float(row, x_index + 2), "length", unit_system, "SI")
        joints.append(Joint(id=row[0], position=[x, y, z]))

    materials: list[Material] = []
    for row in tables.get("MATERIAL PROPERTIES", []):
        if len(row) < 6 or row[0].upper() in ("MATERIAL", "MATERIALID", "ID") or "MATERIALID" in row[0].upper():
            continue
        materials.append(
            Material(
                id=row[0],
                name=row[1],
                type="steel" if "STEEL" in " ".join(row).upper() else "concrete" if "CONCRETE" in " ".join(row).upper() else "other",
                elastic_modulus=convert(_float(row, 2), "stress", unit_system, "SI"),
                shear_modulus=convert(_float(row, 3), "stress", unit_system, "SI"),
                poisson_ratio=_float(row, 4),
                density=convert(_float(row, 5), "mass", unit_system, "SI"),
                thermal_expansion=_float(row, 6) if len(row) > 6 else 0.0,
            )
        )

    frame_sections: list[IShapeSection | RectangularSection | CircularSection | WShapeSection] = []
    for row in tables.get("FRAME SECTION PROPERTIES", []):
        if len(row) < 4 or row[0].upper() in ("SECTION", "SECTIONID", "ID"):
            continue
        section_kind = row[2].upper() if len(row) > 2 else "RECTANGULAR"
        if section_kind in ("I", "ISHAPE", "I-SHAPE"):
            frame_sections.append(
                IShapeSection(
                    id=row[0],
                    material_id=row[1],
                    depth=convert(_float(row, 3), "length", unit_system, "SI"),
                    width=convert(_float(row, 4), "length", unit_system, "SI"),
                    web_thickness=convert(_float(row, 5), "length", unit_system, "SI"),
                    flange_thickness=convert(_float(row, 6), "length", unit_system, "SI"),
                )
            )
        elif section_kind in ("W", "WSHAPE", "W-SHAPE"):
            frame_sections.append(WShapeSection(id=row[0], material_id=row[1], designation=row[3]))
        elif section_kind in ("CIRCLE", "CIRCULAR"):
            frame_sections.append(
                CircularSection(
                    id=row[0],
                    material_id=row[1],
                    diameter=convert(_float(row, 3), "length", unit_system, "SI"),
                )
            )
        else:
            frame_sections.append(
                RectangularSection(
                    id=row[0],
                    material_id=row[1],
                    width=convert(_float(row, 3), "length", unit_system, "SI"),
                    height=convert(_float(row, 4), "length", unit_system, "SI"),
                )
            )

    area_sections: list[AreaSection] = []
    frames: list[Frame] = []
    for row in tables.get("CONNECTIVITY - FRAME", []):
        if len(row) < 4 or row[0].upper() in ("FRAME", "FRAMEID", "ID"):
            continue
        frames.append(Frame(id=row[0], joint_i_id=row[1], joint_j_id=row[2], section_id=row[3]))

    areas: list[Area] = []
    for row in tables.get("CONNECTIVITY - AREA", []):
        if len(row) < 5 or row[0].upper() in ("AREA", "AREAID", "ID"):
            continue
        area_joint_ids = row[1:5]
        # Four-node areas may use all four; three-node areas use -/0 placeholders.
        area_joint_ids = [joint_id for joint_id in area_joint_ids if joint_id not in ("-", "0", "")]
        section_id = row[5] if len(row) > 5 else ""
        areas.append(Area(id=row[0], joint_ids=area_joint_ids, section_id=section_id))  # type: ignore[arg-type]

    restraints: list[Restraint] = []
    for row in tables.get("JOINT RESTRAINT ASSIGNMENTS", []):
        if len(row) < 7 or row[0].upper() in ("JOINT", "JOINTID", "ID"):
            continue
        restraint_id = f"R-{row[0]}"
        restraints.append(
            Restraint(
                id=restraint_id,
                fixed=[token.upper() in ("TRUE", "FIXED", "YES", "1") for token in row[1:7]],
            )
        )
        for joint in joints:
            if joint.id == row[0]:
                joint.restraint_id = restraint_id

    load_patterns: list[LoadPattern] = []
    for row in tables.get("LOAD PATTERN DEFINITIONS", []):
        if len(row) < 2 or row[0].upper() in ("PATTERN", "PATTERNID", "ID"):
            continue
        pattern_type = row[1].upper()
        if pattern_type not in ("DEAD", "LIVE", "WIND", "SEISMIC", "TEMPERATURE", "OTHER"):
            pattern_type = "OTHER"
        load_patterns.append(
            LoadPattern(
                id=row[0],
                name=row[2] if len(row) > 2 else row[0],
                type=pattern_type,
                self_weight_multiplier=_float(row, 3),
            )
        )

    load_cases: list[LoadCase] = []
    for row in tables.get("LOAD CASE DEFINITIONS", []):
        if len(row) < 2 or row[0].upper() in ("CASE", "CASEID", "ID"):
            continue
        load_patterns_for_case: dict[str, float] = {}
        for pair in row[2:]:
            if "*" in pair:
                factor_text, pattern_id = pair.split("*", 1)
                load_patterns_for_case[pattern_id.strip()] = float(factor_text)
        load_cases.append(
            LoadCase(
                id=row[0],
                name=row[1],
                type="linear_static",
                load_patterns=load_patterns_for_case,
            )
        )

    frame_loads: list[FrameLoad] = []
    for row in tables.get("FRAME LOADS", []):
        if len(row) < 6 or row[0].upper() in ("LOAD", "LOADID", "ID"):
            continue
        load_type = row[3].upper()
        if load_type not in ("POINT", "DISTRIBUTED", "TEMPERATURE"):
            load_type = "distributed"
        else:
            load_type = load_type.lower()
        direction = row[4].upper()
        positions = [convert(_float(row, 5), "length", unit_system, "SI")] if len(row) > 5 else []
        values = [convert(_float(row, 6), "force_per_length", unit_system, "SI")] if len(row) > 6 else []
        frame_loads.append(
            FrameLoad(
                id=row[0],
                frame_id=row[1],
                pattern_id=row[2],
                type=load_type,
                direction=direction,
                relative_positions=[positions[0] if positions else 0.0],
                values=values,
            )
        )

    area_loads: list[AreaLoad] = []
    for row in tables.get("AREA LOADS", []):
        if len(row) < 5 or row[0].upper() in ("LOAD", "LOADID", "ID"):
            continue
        load_type = row[3].upper()
        direction = row[4].upper()
        value_index = 5
        if load_type == "TEMPERATURE":
            load_type = "temperature"
        else:
            load_type = "uniform"
        area_loads.append(
            AreaLoad(
                id=row[0],
                area_id=row[1],
                pattern_id=row[2],
                type=load_type,
                direction=direction,
                value=convert(_float(row, value_index), "force_per_area", unit_system, "SI"),
            )
        )

    joint_loads: list[JointLoad] = []
    for row in tables.get("JOINT LOADS - FORCE", []):
        if len(row) < 9 or row[0].upper() in ("LOAD", "LOADID", "ID"):
            continue
        joint_loads.append(
            JointLoad(
                id=row[0],
                joint_id=row[1],
                pattern_id=row[2],
                values=[
                    convert(_float(row, 3), "force", unit_system, "SI"),
                    convert(_float(row, 4), "force", unit_system, "SI"),
                    convert(_float(row, 5), "force", unit_system, "SI"),
                    convert(_float(row, 6), "moment", unit_system, "SI"),
                    convert(_float(row, 7), "moment", unit_system, "SI"),
                    convert(_float(row, 8), "moment", unit_system, "SI"),
                ],
            )
        )

    combinations: list[LoadCombination] = []
    for row in tables.get("COMBINATION DEFINITIONS", []):
        if len(row) < 3 or row[0].upper() in ("COMBINATION", "COMBINATIONID", "ID"):
            continue
        factors: dict[str, float] = {}
        for pair in row[2:]:
            if "*" in pair:
                factor_text, case_id = pair.split("*", 1)
                factors[case_id.strip()] = float(factor_text)
        combinations.append(
            LoadCombination(id=row[0], name=row[1], type="strength", factors=factors)
        )

    model = StructuralModel(
        name=_name_from_program(tables.get("PROGRAM CONTROL", [])),
        units="SI",
        joints=joints,
        materials=materials,
        frame_sections=frame_sections,
        area_sections=area_sections,
        restraints=restraints,
        frames=frames,
        areas=areas,
        load_patterns=load_patterns,
        load_cases=load_cases,
        frame_loads=frame_loads,
        area_loads=area_loads,
        joint_loads=joint_loads,
        combinations=combinations,
    )
    return model


def parse_s2k_file(path: str | Path) -> StructuralModel:
    return parse_s2k(Path(path).read_text(encoding="utf-8"))


def _table(name: str, header: str, rows: Iterable[Iterable[str]]) -> str:
    lines = [f'TABLE "{name}"', header]
    lines.extend(" ".join(str(value) for value in row) for row in rows)
    lines.append("")
    return "\n".join(lines)


def serialize_s2k(model: StructuralModel, unit_system: str = "SI") -> str:
    unit_system_typed = unit_system
    if unit_system_typed not in ("SI", "kN_m_C", "kip_ft_F", "kip_in_F", "Tonf_m_C"):
        raise ValueError(f"Unsupported unit system '{unit_system_typed}'")

    sections = [
        _table(
            "PROGRAM CONTROL",
            "Key Value",
            [
                ("Units", unit_system_typed),
                ("Name", f'"{model.name}"'),
            ],
        ),
        _table(
            "JOINT COORDINATES",
            "JointID CoordSys CoordType X Y Z",
            [
                (
                    joint.id,
                    "Global",
                    "Cartesian",
                    format(convert(joint.position[0], "length", "SI", unit_system_typed), ".12g"),
                    format(convert(joint.position[1], "length", "SI", unit_system_typed), ".12g"),
                    format(convert(joint.position[2], "length", "SI", unit_system_typed), ".12g"),
                )
                for joint in model.joints
            ],
        ),
        _table(
            "MATERIAL PROPERTIES",
            "MaterialID Name E G Nu Density ThermalExpansion",
            [
                (
                    material.id,
                    f'"{material.name}"',
                    format(convert(material.elastic_modulus, "stress", "SI", unit_system_typed), ".12g"),
                    format(convert(material.shear_modulus, "stress", "SI", unit_system_typed), ".12g"),
                    format(material.poisson_ratio, ".12g"),
                    format(convert(material.density, "mass", "SI", unit_system_typed), ".12g"),
                    format(material.thermal_expansion, ".12g"),
                )
                for material in model.materials
            ],
        ),
    ]

    section_rows: list[tuple[str, str, str, str, str, str, str]] = []
    for section in model.frame_sections:
        if isinstance(section, IShapeSection):
            section_rows.append((
                section.id, section.material_id, "I",
                format(convert(section.depth, "length", "SI", unit_system_typed), ".12g"),
                format(convert(section.width, "length", "SI", unit_system_typed), ".12g"),
                format(convert(section.web_thickness, "length", "SI", unit_system_typed), ".12g"),
                format(convert(section.flange_thickness, "length", "SI", unit_system_typed), ".12g"),
            ))
        elif isinstance(section, WShapeSection):
            section_rows.append((section.id, section.material_id, "W", section.designation, "", "", ""))
        elif isinstance(section, RectangularSection):
            section_rows.append((
                section.id, section.material_id, "RECTANGULAR",
                format(convert(section.width, "length", "SI", unit_system_typed), ".12g"),
                format(convert(section.height, "length", "SI", unit_system_typed), ".12g"),
                "", "",
            ))
        elif isinstance(section, CircularSection):
            section_rows.append((
                section.id, section.material_id, "CIRCULAR",
                format(convert(section.diameter, "length", "SI", unit_system_typed), ".12g"),
                "", "", "",
            ))
    sections.append(
        _table(
            "FRAME SECTION PROPERTIES",
            "SectionID MaterialID Shape Dimension1 Dimension2 Dimension3 Dimension4",
            section_rows,
        )
    )
    area_rows = []
    for area in model.areas:
        joint_row = list(area.joint_ids)
        while len(joint_row) < 4:
            joint_row.append("-")
        area_rows.append((area.id, *joint_row, area.section_id))

    restraint_rows = []
    restraint_by_joint = {
        joint.id: next(
            (restraint for restraint in model.restraints if restraint.id == joint.restraint_id),
            None,
        )
        for joint in model.joints
    }
    for joint in model.joints:
        restraint = restraint_by_joint[joint.id]
        fixed = restraint.fixed if restraint else [False] * 6
        restraint_rows.append(
            (
                joint.id,
                *(["FIXED" if fixed[index] else "FREE" for index in range(6)]),
            )
        )

    area_load_rows = [
        (
            load.id,
            load.area_id,
            load.pattern_id,
            load.type.upper(),
            load.direction,
            format(convert(load.value, "force_per_area", "SI", unit_system_typed), ".12g"),
        )
        for load in model.area_loads
    ]

    sections.extend([
        _table(
            "CONNECTIVITY - FRAME",
            "FrameID JointI JointJ SectionID",
            [(frame.id, frame.joint_i_id, frame.joint_j_id, frame.section_id) for frame in model.frames],
        ),
        _table(
            "CONNECTIVITY - AREA",
            "AreaID Joint1 Joint2 Joint3 Joint4 SectionID",
            area_rows,
        ),
        _table(
            "JOINT RESTRAINT ASSIGNMENTS",
            "JointID U1 U2 U3 R1 R2 R3",
            restraint_rows,
        ),
        _table(
            "LOAD PATTERN DEFINITIONS",
            "PatternID Type Name SelfWeightMultiplier",
            [(pattern.id, pattern.type, f'"{pattern.name}"', format(pattern.self_weight_multiplier, ".12g")) for pattern in model.load_patterns],
        ),
        _table(
            "LOAD CASE DEFINITIONS",
            "CaseID Name PatternFactors",
            [
                (
                    load_case.id,
                    f'"{load_case.name}"',
                    " ".join(f"{factor:.12g}*{pattern_id}" for pattern_id, factor in load_case.load_patterns.items()),
                )
                for load_case in model.load_cases
            ],
        ),
        _table(
            "FRAME LOADS",
            "LoadID FrameID PatternID Type Direction Position Value",
            [
                (
                    load.id,
                    load.frame_id,
                    load.pattern_id,
                    load.type.upper(),
                    load.direction,
                    format(convert(load.relative_positions[0], "length", "SI", unit_system_typed), ".12g") if load.relative_positions else "0",
                    format(convert(load.values[0], "force_per_length", "SI", unit_system_typed), ".12g") if load.values else "0",
                )
                for load in model.frame_loads
            ],
        ),
        _table(
            "JOINT LOADS - FORCE",
            "LoadID JointID PatternID F1 F2 F3 M1 M2 M3",
            [
                (
                    load.id,
                    load.joint_id,
                    load.pattern_id,
                    format(convert(load.values[0], "force", "SI", unit_system_typed), ".12g"),
                    format(convert(load.values[1], "force", "SI", unit_system_typed), ".12g"),
                    format(convert(load.values[2], "force", "SI", unit_system_typed), ".12g"),
                    format(convert(load.values[3], "moment", "SI", unit_system_typed), ".12g"),
                    format(convert(load.values[4], "moment", "SI", unit_system_typed), ".12g"),
                    format(convert(load.values[5], "moment", "SI", unit_system_typed), ".12g"),
                )
                for load in model.joint_loads
            ],
        ),
        _table(
            "AREA LOADS",
            "LoadID AreaID PatternID Type Direction Value",
            area_load_rows,
        ),
        _table(
            "COMBINATION DEFINITIONS",
            "CombinationID Name CaseFactors",
            [
                (
                    combination.id,
                    f'"{combination.name}"',
                    " ".join(f"{factor:.12g}*{case_id}" for case_id, factor in combination.factors.items()),
                )
                for combination in model.combinations
            ],
        ),
    ])
    return "\n".join(sections).rstrip() + "\n"

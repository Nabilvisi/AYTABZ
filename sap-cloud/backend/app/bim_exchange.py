from __future__ import annotations

import re

from sap_cloud_shared import StructuralModel

MAX_IFC_BYTES = 2_000_000

_ENTITY_RE = re.compile(r"^\s*#(\d+)\s*=\s*([A-Z0-9_]+)\s*\((.*)\)\s*;\s*$")
_STR_RE = re.compile(r"^'(.*)'$")


def _split_top_args(arg_str: str) -> list[str]:
    args: list[str] = []
    buf: list[str] = []
    depth = 0
    in_str = False
    for ch in arg_str:
        if ch == "'" and (not buf or buf[-1] != "\\"):
            in_str = not in_str
            buf.append(ch)
        elif not in_str:
            if ch == "(":
                depth += 1
                buf.append(ch)
            elif ch == ")":
                depth = max(0, depth - 1)
                buf.append(ch)
            elif ch == "," and depth == 0:
                args.append("".join(buf).strip())
                buf = []
            else:
                buf.append(ch)
        else:
            buf.append(ch)
    if buf or arg_str.strip().endswith(","):
        args.append("".join(buf).strip())
    return args


def _unquote(token: str) -> str:
    m = _STR_RE.match(token.strip())
    return m.group(1) if m else token.strip()


def _parse_tuple_floats(token: str) -> list[float]:
    inner = token.strip().lstrip("(").rstrip(")")
    if not inner:
        return []
    return [float(p.strip()) for p in inner.split(",") if p.strip()]


def _parse_tuple_refs(token: str) -> list[int]:
    inner = token.strip().lstrip("(").rstrip(")")
    if not inner:
        return []
    return [int(p.strip().lstrip("#")) for p in inner.split(",") if p.strip().startswith("#")]


def export_ifc(model: StructuralModel) -> str:
    """Export StructuralModel to clean-room ISO-10303-21 IFC4 structural ASCII format."""
    lines = [
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('ViewDefinition [StructuralAnalysisView]'),'2;1');",
        f"FILE_NAME('{model.name}.ifc','2026-12-23T00:00:00',('SAP-Cloud'),('SAP-Cloud'),'IFC4','SAP-Cloud Clean-Room','');",
        "FILE_SCHEMA(('IFC4'));",
        "ENDSEC;",
        "DATA;",
    ]
    next_id = 1

    def alloc() -> int:
        nonlocal next_id
        eid = next_id
        next_id += 1
        return eid

    proj_id = alloc()
    lines.append(f"#{proj_id}=IFCPROJECT('0001',$,'{model.name}',$,$,$,$,$,$);")
    sam_id = alloc()
    lines.append(f"#{sam_id}=IFCSTRUCTURALANALYSISMODEL('SAM1',$,'{model.name}',$,$,.NOTDEFINED.,$,$,$);")

    restraint_map = {r.id: r.fixed for r in model.restraints}
    joint_ifc_id: dict[str, int] = {}
    for j in model.joints:
        pt_id = alloc()
        x, y, z = j.position
        lines.append(f"#{pt_id}=IFCCARTESIANPOINT(({x:.6g},{y:.6g},{z:.6g}));")
        conn_id = alloc()
        fixed = restraint_map.get(j.restraint_id or "", [False] * 6)
        fix_str = ",".join(".T." if f else ".F." for f in fixed)
        lines.append(f"#{conn_id}=IFCSTRUCTURALPOINTCONNECTION('{j.id}',$,'{j.id}',$,#{pt_id},({fix_str}));")
        joint_ifc_id[j.id] = conn_id

    for f in model.frames:
        mem_id = alloc()
        ji = joint_ifc_id[f.joint_i_id]
        jj = joint_ifc_id[f.joint_j_id]
        lines.append(f"#{mem_id}=IFCSTRUCTURALCURVEMEMBER('{f.id}',$,'{f.section_id}',$,(#{ji},#{jj}),.RIGID_JOINED_MEMBER.);")

    for a in model.areas:
        surf_id = alloc()
        refs = ",".join(f"#{joint_ifc_id[jid]}" for jid in a.joint_ids)
        lines.append(f"#{surf_id}=IFCSTRUCTURALSURFACEMEMBER('{a.id}',$,'{a.section_id}',$,({refs}),.SHELL.);")

    lines.append("ENDSEC;")
    lines.append("END-ISO-10303-21;")
    return "\n".join(lines) + "\n"


def parse_ifc(text: str, max_bytes: int = MAX_IFC_BYTES) -> StructuralModel:
    """Safely parse clean-room ISO-10303-21 IFC4 structural entities into a validated StructuralModel."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("IFC payload is empty.")
    if len(text.encode("utf-8")) > max_bytes:
        raise ValueError(f"IFC payload exceeds maximum allowed size of {max_bytes} bytes.")
    if "ISO-10303-21;" not in text or "END-ISO-10303-21;" not in text:
        raise ValueError("Invalid IFC STEP file: missing ISO-10303-21 header or footer.")

    entities: dict[int, tuple[str, list[str]]] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line.startswith("#"):
            continue
        m = _ENTITY_RE.match(line)
        if not m:
            raise ValueError(f"Malformed IFC entity line: {line[:80]}")
        eid = int(m.group(1))
        etype = m.group(2).upper()
        args = _split_top_args(m.group(3))
        entities[eid] = (etype, args)

    project_name = "Imported IFC Model"
    points: dict[int, list[float]] = {}
    for eid, (etype, args) in entities.items():
        if etype == "IFCPROJECT" and len(args) >= 3:
            cand = _unquote(args[2])
            if cand and cand != "$":
                project_name = cand
        elif etype == "IFCCARTESIANPOINT" and args:
            coords = _parse_tuple_floats(args[0])
            while len(coords) < 3:
                coords.append(0.0)
            points[eid] = coords[:3]

    restraints: list[dict] = []
    restraint_cache: dict[tuple[bool, ...], str] = {}
    joints: list[dict] = []
    conn_to_joint_id: dict[int, str] = {}

    for eid, (etype, args) in entities.items():
        if etype == "IFCSTRUCTURALPOINTCONNECTION" and len(args) >= 5:
            jid = _unquote(args[0]) or f"J{eid}"
            pt_ref = int(args[4].strip().lstrip("#")) if args[4].strip().startswith("#") else None
            if pt_ref is None or pt_ref not in points:
                raise ValueError(f"Point connection '{jid}' references missing IFCCARTESIANPOINT.")
            restraint_id = None
            if len(args) >= 6 and args[5].strip().startswith("("):
                flags = tuple(tok.strip().upper() == ".T." for tok in args[5].strip().lstrip("(").rstrip(")").split(","))
                if len(flags) == 6 and any(flags):
                    if flags not in restraint_cache:
                        rid = f"R_{len(restraint_cache) + 1}"
                        restraint_cache[flags] = rid
                        restraints.append({"id": rid, "fixed": list(flags)})
                    restraint_id = restraint_cache[flags]
            conn_to_joint_id[eid] = jid
            joints.append({"id": jid, "position": points[pt_ref], "restraint_id": restraint_id})

    if not joints:
        raise ValueError("No IFCSTRUCTURALPOINTCONNECTION entities found in IFC file.")

    seen_sections: set[str] = set()
    frame_sections: list[dict] = []
    frames: list[dict] = []
    area_sections: list[dict] = []
    areas: list[dict] = []

    for eid, (etype, args) in entities.items():
        if etype == "IFCSTRUCTURALCURVEMEMBER" and len(args) >= 5:
            fid = _unquote(args[0]) or f"F{eid}"
            sec_id = _unquote(args[2]) or "W12X40"
            refs = _parse_tuple_refs(args[4])
            if len(refs) != 2 or refs[0] not in conn_to_joint_id or refs[1] not in conn_to_joint_id:
                raise ValueError(f"Curve member '{fid}' has invalid joint references.")
            if sec_id not in seen_sections:
                seen_sections.add(sec_id)
                frame_sections.append({"kind": "w_shape", "id": sec_id, "material_id": "STEEL", "designation": "W12X40"})
            frames.append({
                "id": fid,
                "joint_i_id": conn_to_joint_id[refs[0]],
                "joint_j_id": conn_to_joint_id[refs[1]],
                "section_id": sec_id,
            })
        elif etype == "IFCSTRUCTURALSURFACEMEMBER" and len(args) >= 5:
            aid = _unquote(args[0]) or f"A{eid}"
            sec_id = _unquote(args[2]) or "SLAB"
            refs = _parse_tuple_refs(args[4])
            if len(refs) not in (3, 4) or any(r not in conn_to_joint_id for r in refs):
                raise ValueError(f"Surface member '{aid}' has invalid joint references.")
            if sec_id not in seen_sections:
                seen_sections.add(sec_id)
                area_sections.append({"id": sec_id, "material_id": "STEEL", "thickness": 0.2, "type": "shell"})
            areas.append({
                "id": aid,
                "joint_ids": [conn_to_joint_id[r] for r in refs],
                "section_id": sec_id,
            })

    return StructuralModel.model_validate({
        "name": project_name,
        "units": "SI",
        "materials": [{
            "id": "STEEL",
            "name": "Structural Steel",
            "type": "steel",
            "elastic_modulus": 200e9,
            "shear_modulus": 77e9,
            "poisson_ratio": 0.3,
            "density": 7850.0,
        }],
        "frame_sections": frame_sections,
        "area_sections": area_sections,
        "restraints": restraints,
        "joints": joints,
        "frames": frames,
        "areas": areas,
    })

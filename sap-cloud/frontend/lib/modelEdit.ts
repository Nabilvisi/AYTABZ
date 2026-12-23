import type { StructuralModelPayload } from "./api";

export function updateJointCoord(
  model: StructuralModelPayload,
  jointId: string,
  axis: 0 | 1 | 2,
  siValue: number,
): StructuralModelPayload {
  return {
    ...model,
    joints: model.joints.map((j) => {
      if (j.id !== jointId) return j;
      const pos: [number, number, number] = [...j.position];
      pos[axis] = siValue;
      return { ...j, position: pos };
    }),
  };
}

export function updateJointRestraint(
  model: StructuralModelPayload,
  jointId: string,
  restraintId: string | null,
): StructuralModelPayload {
  return {
    ...model,
    joints: model.joints.map((j) =>
      j.id === jointId ? { ...j, restraint_id: restraintId || null } : j,
    ),
  };
}

export function updateFrameSection(
  model: StructuralModelPayload,
  frameId: string,
  sectionId: string,
): StructuralModelPayload {
  return {
    ...model,
    frames: model.frames.map((f) =>
      f.id === frameId ? { ...f, section_id: sectionId } : f,
    ),
  };
}

export function updateFrameJoints(
  model: StructuralModelPayload,
  frameId: string,
  jointI: string,
  jointJ: string,
): StructuralModelPayload {
  if (jointI === jointJ) return model;
  return {
    ...model,
    frames: model.frames.map((f) =>
      f.id === frameId ? { ...f, joint_i_id: jointI, joint_j_id: jointJ } : f,
    ),
  };
}

export function updateSectionDesignation(
  model: StructuralModelPayload,
  sectionId: string,
  designation: string,
): StructuralModelPayload {
  return {
    ...model,
    frame_sections: model.frame_sections.map((s) =>
      s.id === sectionId ? { ...s, designation: designation.toUpperCase() } : s,
    ),
  };
}

export function updateSectionDimension(
  model: StructuralModelPayload,
  sectionId: string,
  field: "width" | "height" | "depth" | "diameter" | "web_thickness" | "flange_thickness",
  siValue: number,
): StructuralModelPayload {
  if (!(siValue > 0)) return model;
  return {
    ...model,
    frame_sections: model.frame_sections.map((s) =>
      s.id === sectionId ? { ...s, [field]: siValue } : s,
    ),
  };
}

export function updateFrameLoadValue(
  model: StructuralModelPayload,
  loadId: string,
  siValue: number,
): StructuralModelPayload {
  return {
    ...model,
    frame_loads: (model.frame_loads ?? []).map((fl) =>
      fl.id === loadId ? { ...fl, values: [siValue] } : fl,
    ),
  };
}

export function updateFrameLoadPosition(
  model: StructuralModelPayload,
  loadId: string,
  relPos: number,
): StructuralModelPayload {
  const clamped = Math.min(1, Math.max(0, relPos));
  return {
    ...model,
    frame_loads: (model.frame_loads ?? []).map((fl) =>
      fl.id === loadId ? { ...fl, relative_positions: [clamped] } : fl,
    ),
  };
}

export function updateFrameLoadDirection(
  model: StructuralModelPayload,
  loadId: string,
  direction: string,
): StructuralModelPayload {
  return {
    ...model,
    frame_loads: (model.frame_loads ?? []).map((fl) =>
      fl.id === loadId ? { ...fl, direction } : fl,
    ),
  };
}

export function updateJointLoadComponent(
  model: StructuralModelPayload,
  loadId: string,
  index: 0 | 1 | 2 | 3 | 4 | 5,
  siValue: number,
): StructuralModelPayload {
  return {
    ...model,
    joint_loads: (model.joint_loads ?? []).map((jl) => {
      if (jl.id !== loadId) return jl;
      const values: [number, number, number, number, number, number] = [...jl.values];
      values[index] = siValue;
      return { ...jl, values };
    }),
  };
}

export function updateAreaLoadValue(
  model: StructuralModelPayload,
  loadId: string,
  siValue: number,
): StructuralModelPayload {
  return {
    ...model,
    area_loads: (model.area_loads ?? []).map((al) =>
      al.id === loadId ? { ...al, value: siValue } : al,
    ),
  };
}

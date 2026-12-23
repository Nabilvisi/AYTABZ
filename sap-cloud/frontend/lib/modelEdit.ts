import type { StructuralModelPayload } from "./api";

export interface ModelHistory {
  past: StructuralModelPayload[];
  present: StructuralModelPayload;
  future: StructuralModelPayload[];
}

export function createModelHistory(initial: StructuralModelPayload): ModelHistory {
  return { past: [], present: initial, future: [] };
}

export function pushModelHistory(history: ModelHistory, next: StructuralModelPayload): ModelHistory {
  return {
    past: [...history.past.slice(-29), history.present],
    present: next,
    future: [],
  };
}

export function undoModelHistory(history: ModelHistory): ModelHistory {
  if (!history.past.length) return history;
  return {
    past: history.past.slice(0, -1),
    present: history.past[history.past.length - 1],
    future: [history.present, ...history.future].slice(0, 30),
  };
}

export function redoModelHistory(history: ModelHistory): ModelHistory {
  if (!history.future.length) return history;
  return {
    past: [...history.past.slice(-29), history.present],
    present: history.future[0],
    future: history.future.slice(1),
  };
}

export function uniqueId(prefix: string, used: string[]): string {
  let n = 1;
  while (used.includes(`${prefix}${n}`)) n += 1;
  return `${prefix}${n}`;
}

export function addJoint(model: StructuralModelPayload, position: [number, number, number] = [0, 0, 0]): StructuralModelPayload {
  const id = uniqueId("J", model.joints.map((x) => x.id));
  return { ...model, joints: [...model.joints, { id, position, restraint_id: null }] };
}

export function deleteJoint(model: StructuralModelPayload, jointId: string): StructuralModelPayload {
  return {
    ...model,
    joints: model.joints.filter((j) => j.id !== jointId),
    frames: model.frames.filter((f) => f.joint_i_id !== jointId && f.joint_j_id !== jointId),
    areas: (model.areas ?? []).filter((a) => !a.joint_ids.includes(jointId)).map((a) => ({
      ...a,
      joint_ids: a.joint_ids.filter((id) => id !== jointId),
    })),
    joint_loads: (model.joint_loads ?? []).filter((l) => l.joint_id !== jointId),
  };
}

export function addFrame(model: StructuralModelPayload, jointI?: string, jointJ?: string): StructuralModelPayload {
  if (model.joints.length < 2) return model;
  const i = jointI ?? model.joints[0].id;
  const j = jointJ ?? model.joints[1].id;
  if (i === j) return model;
  const id = uniqueId("B", model.frames.map((x) => x.id));
  const section = model.frame_sections[0];
  if (!section) return model;
  return { ...model, frames: [...model.frames, { id, joint_i_id: i, joint_j_id: j, section_id: section.id }] };
}

export function deleteFrame(model: StructuralModelPayload, frameId: string): StructuralModelPayload {
  return {
    ...model,
    frames: model.frames.filter((f) => f.id !== frameId),
    frame_loads: (model.frame_loads ?? []).filter((l) => l.frame_id !== frameId),
  };
}

export function addArea(model: StructuralModelPayload, jointIds?: string[]): StructuralModelPayload {
  const ids = jointIds ?? model.joints.slice(0, 4).map((j) => j.id);
  if (ids.length < 3 || ids.length > 4) return model;
  const section = model.area_sections?.[0];
  if (!section) return model;
  const id = uniqueId("A", (model.areas ?? []).map((x) => x.id));
  return { ...model, areas: [...(model.areas ?? []), { id, joint_ids: ids, section_id: section.id }] };
}

export function deleteArea(model: StructuralModelPayload, areaId: string): StructuralModelPayload {
  return {
    ...model,
    areas: (model.areas ?? []).filter((a) => a.id !== areaId),
    area_loads: (model.area_loads ?? []).filter((l) => l.area_id !== areaId),
  };
}

export function deleteFrameLoad(model: StructuralModelPayload, loadId: string): StructuralModelPayload {
  return { ...model, frame_loads: (model.frame_loads ?? []).filter((l) => l.id !== loadId) };
}
export function deleteJointLoad(model: StructuralModelPayload, loadId: string): StructuralModelPayload {
  return { ...model, joint_loads: (model.joint_loads ?? []).filter((l) => l.id !== loadId) };
}
export function deleteAreaLoad(model: StructuralModelPayload, loadId: string): StructuralModelPayload {
  return { ...model, area_loads: (model.area_loads ?? []).filter((l) => l.id !== loadId) };
}

export function addCombination(model: StructuralModelPayload, id?: string): StructuralModelPayload {
  const combos = model.combinations ?? [];
  const newId = id ?? uniqueId("COMBO", combos.map((x) => x.id));
  return { ...model, combinations: [...combos, { id: newId, name: newId, factors: {} }] };
}

export function deleteCombination(model: StructuralModelPayload, comboId: string): StructuralModelPayload {
  return { ...model, combinations: (model.combinations ?? []).filter((x) => x.id !== comboId) };
}

export function updateCombinationFactor(
  model: StructuralModelPayload,
  comboId: string,
  caseId: string,
  factor: number,
): StructuralModelPayload {
  if (!Number.isFinite(factor)) throw new Error("Combination factor must be finite.");
  return {
    ...model,
    combinations: (model.combinations ?? []).map((combo) => {
      if (combo.id !== comboId) return combo;
      const factors = { ...combo.factors };
      if (factor === 0) delete factors[caseId];
      else factors[caseId] = factor;
      return { ...combo, factors };
    }),
  };
}

export function createLrfdCombinationPresets(model: StructuralModelPayload): StructuralModelPayload {
  const cases = model.load_cases ?? [];
  const byType = (type: string) => cases.find((c) => c.load_patterns && Object.keys(c.load_patterns).length > 0 && c.id.toUpperCase().includes(type))?.id;
  const dead = cases.find((c) => c.load_patterns && Object.keys(c.load_patterns).some((p) => p.toUpperCase().includes("D")))?.id;
  const live = cases.find((c) => c.load_patterns && Object.keys(c.load_patterns).some((p) => p.toUpperCase().includes("L")))?.id;
  const wind = cases.find((c) => c.load_patterns && Object.keys(c.load_patterns).some((p) => p.toUpperCase().includes("W")))?.id;
  const seismic = cases.find((c) => c.load_patterns && Object.keys(c.load_patterns).some((p) => p.toUpperCase().includes("E")))?.id;
  const patterns = { D: dead, L: live, W: wind, E: seismic };
  const presets: Array<[string, Record<string, number>]> = [
    ["LRFD-1.4D", patterns.D ? { [patterns.D]: 1.4 } : {}],
    ["LRFD-1.2D1.6L", patterns.D && patterns.L ? { [patterns.D]: 1.2, [patterns.L]: 1.6 } : {}],
    ["LRFD-1.2D1.0L1.0W", patterns.D && patterns.L && patterns.W ? { [patterns.D]: 1.2, [patterns.L]: 1.0, [patterns.W]: 1.0 } : {}],
    ["LRFD-1.2D1.0E1.0L", patterns.D && patterns.E && patterns.L ? { [patterns.D]: 1.2, [patterns.E]: 1.0, [patterns.L]: 1.0 } : {}],
    ["LRFD-0.9D1.0W", patterns.D && patterns.W ? { [patterns.D]: 0.9, [patterns.W]: 1.0 } : {}],
    ["LRFD-0.9D1.0E", patterns.D && patterns.E ? { [patterns.D]: 0.9, [patterns.E]: 1.0 } : {}],
  ];
  return {
    ...model,
    combinations: presets
      .filter(([, factors]) => Object.keys(factors).length > 0)
      .map(([id, factors]) => ({ id, name: id, factors })),
  };
}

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

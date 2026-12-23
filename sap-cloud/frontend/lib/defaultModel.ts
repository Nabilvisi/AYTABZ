import type { StructuralModelPayload } from "./api";

// Matches backend agent._make_portal(span=6.0, height=3.5, w=15_000.0) in canonical SI.
export const DEFAULT_PORTAL_MODEL: StructuralModelPayload = {
  name: "Portal frame 6.00 m x 3.50 m",
  units: "SI",
  materials: [
    {
      id: "STEEL",
      name: "ASTM A992 Steel",
      type: "steel",
      elastic_modulus: 200e9,
      shear_modulus: 77e9,
      poisson_ratio: 0.3,
      density: 7850,
    },
  ],
  frame_sections: [
    {
      kind: "w_shape",
      id: "W12X40",
      material_id: "STEEL",
      designation: "W12X40",
    },
  ],
  restraints: [
    {
      id: "FIX",
      fixed: [true, true, true, true, true, true],
    },
  ],
  joints: [
    { id: "J1", position: [0.0, 0.0, 0.0], restraint_id: "FIX" },
    { id: "J2", position: [6.0, 0.0, 0.0], restraint_id: "FIX" },
    { id: "J3", position: [0.0, 0.0, 3.5] },
    { id: "J4", position: [6.0, 0.0, 3.5] },
  ],
  frames: [
    { id: "C1", joint_i_id: "J1", joint_j_id: "J3", section_id: "W12X40" },
    { id: "C2", joint_i_id: "J2", joint_j_id: "J4", section_id: "W12X40" },
    { id: "B1", joint_i_id: "J3", joint_j_id: "J4", section_id: "W12X40" },
  ],
  load_patterns: [
    { id: "DL", name: "Dead", type: "DEAD", self_weight_multiplier: 1.0 },
  ],
  load_cases: [
    { id: "LC1", name: "Dead", type: "linear_static", load_patterns: { DL: 1.0 } },
  ],
  frame_loads: [
    {
      id: "FL1",
      frame_id: "B1",
      pattern_id: "DL",
      type: "distributed",
      direction: "V3",
      relative_positions: [0.0, 1.0],
      values: [-15000.0],
    },
  ],
  area_loads: [],
  joint_loads: [],
  areas: [],
  area_sections: [],
};

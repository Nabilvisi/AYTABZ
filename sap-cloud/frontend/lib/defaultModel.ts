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

// Exact M1 acceptance benchmark matching backend tests/benchmarks/test_first_cantilever.py:
// L = 6.0 m, E = 200 GPa, I = 8e-5 m^4 (b = 0.1 m, h = (12*I/b)^(1/3)), P = 10 kN downward at FREE-END.
// Closed-form Euler-Bernoulli reference: tip disp = 45.00 mm, fixed-end moment = 60.00 kN·m.
const CANTILEVER_WIDTH_M = 0.1;
const CANTILEVER_SECOND_MOMENT_M4 = 8e-5;
const CANTILEVER_HEIGHT_M = Math.cbrt((12.0 * CANTILEVER_SECOND_MOMENT_M4) / CANTILEVER_WIDTH_M);

export const CANTILEVER_BENCHMARK_MODEL: StructuralModelPayload = {
  name: "6 m Cantilever Benchmark (10 kN)",
  units: "SI",
  materials: [
    {
      id: "STEEL",
      name: "Structural Steel",
      type: "steel",
      elastic_modulus: 200e9,
      shear_modulus: 77e9,
      poisson_ratio: 0.3,
      density: 0.0,
    },
  ],
  frame_sections: [
    {
      kind: "rectangular",
      id: "SECTION",
      material_id: "STEEL",
      width: CANTILEVER_WIDTH_M,
      height: CANTILEVER_HEIGHT_M,
    },
  ],
  restraints: [
    {
      id: "FIXED",
      fixed: [true, true, true, true, true, true],
    },
  ],
  joints: [
    { id: "FIXED-END", position: [0.0, 0.0, 0.0], restraint_id: "FIXED" },
    { id: "FREE-END", position: [6.0, 0.0, 0.0] },
  ],
  frames: [
    { id: "CANTILEVER", joint_i_id: "FIXED-END", joint_j_id: "FREE-END", section_id: "SECTION" },
  ],
  load_patterns: [
    { id: "LOAD", name: "Tip Load", type: "OTHER", self_weight_multiplier: 0.0 },
  ],
  load_cases: [
    { id: "LC1", name: "Tip Load", type: "linear_static", load_patterns: { LOAD: 1.0 } },
  ],
  frame_loads: [],
  area_loads: [],
  joint_loads: [
    {
      id: "TIP-LOAD",
      joint_id: "FREE-END",
      pattern_id: "LOAD",
      values: [0.0, 0.0, -10000.0, 0.0, 0.0, 0.0],
    },
  ],
  areas: [],
  area_sections: [],
};

export type ModelPresetId = "portal" | "cantilever";

export const MODEL_PRESETS: Record<ModelPresetId, { label: string; model: StructuralModelPayload; defaultSelected: string }> = {
  portal: {
    label: "Portal Frame (6 m × 3.5 m)",
    model: DEFAULT_PORTAL_MODEL,
    defaultSelected: "B1",
  },
  cantilever: {
    label: "6 m Cantilever Benchmark (10 kN)",
    model: CANTILEVER_BENCHMARK_MODEL,
    defaultSelected: "CANTILEVER",
  },
};

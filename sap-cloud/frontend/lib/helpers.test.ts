import { describe, expect, it } from "vitest";

import { memberLocalAxes, modelExtent, toThreeArray } from "./geometry";
import { CANTILEVER_BENCHMARK_MODEL, DEFAULT_PORTAL_MODEL } from "./defaultModel";
import { buildCalculationReport } from "./report";
import { display, formatDisp, formatNumber, toSiInput } from "./units";
import {
  addJoint,
  deleteJoint,
  addFrame,
  deleteFrame,
  addCombination,
  deleteCombination,
  createLrfdCombinationPresets,
  updateCombinationFactor,
  createModelHistory,
  pushModelHistory,
  undoModelHistory,
  redoModelHistory,
} from "./modelEdit";

describe("units, geometry, and report helpers", () => {
  it("converts and formats display quantities cleanly", () => {
    expect(display(6, "length", "kip_ft_F")).toBeCloseTo(19.685039, 4);
    expect(toSiInput("19.685039", "length", "kip_ft_F")).toBeCloseTo(6, 4);
    expect(toSiInput("not-a-number", "length", "SI")).toBeNull();
    expect(formatNumber(0)).toBe("0.000");
    expect(formatNumber(250000)).toBe("2.500e+5");
    expect(formatDisp(0.002, "SI")).toBe("2.00 mm");
    expect(formatDisp(0.0254, "kip_ft_F")).toBe("1.00 in");
  });

  describe("immutable model CRUD and history", () => {
    it("adds and deletes joints, frames, and combinations without mutating input", () => {
      const original = DEFAULT_PORTAL_MODEL;
      const withJoint = addJoint(original);
      expect(withJoint).not.toBe(original);
      expect(withJoint.joints.length).toBe(original.joints.length + 1);
      const cleaned = deleteJoint(withJoint, withJoint.joints[withJoint.joints.length - 1].id);
      expect(cleaned.joints.length).toBe(original.joints.length);

      const withFrame = addFrame(original);
      expect(withFrame.frames.length).toBe(original.frames.length + 1);
      const frameCleaned = deleteFrame(withFrame, withFrame.frames[withFrame.frames.length - 1].id);
      expect(frameCleaned.frames.length).toBe(original.frames.length);

      const combo = addCombination(original);
      expect((combo.combinations ?? []).length).toBe((original.combinations ?? []).length + 1);
      const comboId = (combo.combinations ?? []).at(-1)!.id;
      expect((deleteCombination(combo, comboId).combinations ?? []).length).toBe((original.combinations ?? []).length);
      const withFactor = updateCombinationFactor(combo, comboId, "LC1", 1.25);
      expect(withFactor.combinations?.at(-1)?.factors.LC1).toBe(1.25);
      expect(combo.combinations?.at(-1)?.factors.LC1).toBeUndefined();
      expect(updateCombinationFactor(withFactor, comboId, "LC1", 0).combinations?.at(-1)?.factors.LC1).toBeUndefined();

      const presets = createLrfdCombinationPresets(original);
      expect(presets.combinations?.length).toBeGreaterThan(0);
    });

    it("restores snapshots through undo and redo", () => {
      let history = createModelHistory(DEFAULT_PORTAL_MODEL);
      const edited = addJoint(DEFAULT_PORTAL_MODEL);
      history = pushModelHistory(history, edited);
      expect(history.present.joints.length).toBe(DEFAULT_PORTAL_MODEL.joints.length + 1);
      history = undoModelHistory(history);
      expect(history.present.joints.length).toBe(DEFAULT_PORTAL_MODEL.joints.length);
      history = redoModelHistory(history);
      expect(history.present.joints.length).toBe(DEFAULT_PORTAL_MODEL.joints.length + 1);
    });
  });

  it("matches backend local axes rules for horizontal and vertical members", () => {
    const beam = memberLocalAxes([0, 0, 0], [6, 0, 0]);
    expect(beam.length).toBeCloseTo(6, 9);
    expect(beam.e1).toEqual([1, 0, 0]);
    expect(beam.e2).toEqual([0, 1, 0]);
    expect(beam.e3).toEqual([0, 0, 1]);

    const col = memberLocalAxes([0, 0, 0], [0, 0, 3.5]);
    expect(col.length).toBeCloseTo(3.5, 9);
    expect(col.e1).toEqual([0, 0, 1]);
    expect(col.e2).toEqual([0, 1, 0]);
    expect(col.e3).toEqual([-1, 0, 0]);

    expect(toThreeArray([1, 2, 3])).toEqual([1, 3, -2]);
    expect(modelExtent(DEFAULT_PORTAL_MODEL)).toBeGreaterThan(6);
  });

  it("generates Markdown calculation report with _Not run_ markers when empty", () => {
    const md = buildCalculationReport({
      model: DEFAULT_PORTAL_MODEL,
      unitSystem: "kN_m_C",
      staticResult: null,
      modalResult: null,
      spectrumResult: null,
      pDeltaResult: null,
      pushoverResult: null,
      steelChecks: [],
      concreteChecks: [],
      provider: "deterministic",
      citations: ["6-DOF Direct Stiffness Solver"],
      generatedAt: "2026-12-22 00:00:00 UTC",
    });
    expect(md).toContain("## 1. Model Geometry & Loads");
    expect(md).toContain("## 2. Analysis Summary");
    expect(md).toContain("## 3. Design Checks");
    expect(md).toContain("## 4. Provenance");
    expect(md).toContain("_Not run_");
    expect(md).toContain("kN_m_C");
    expect(md).toContain("Known Limitations");
  });

  it("defines exact 6 m cantilever benchmark preset and renders provenance in report", () => {
    expect(CANTILEVER_BENCHMARK_MODEL.joints).toHaveLength(2);
    expect(CANTILEVER_BENCHMARK_MODEL.frames).toHaveLength(1);
    expect(CANTILEVER_BENCHMARK_MODEL.materials?.[0].density).toBe(0);
    expect(CANTILEVER_BENCHMARK_MODEL.load_patterns?.[0].self_weight_multiplier).toBe(0);
    expect(CANTILEVER_BENCHMARK_MODEL.joint_loads?.[0].values[2]).toBe(-10000);
    const sec = CANTILEVER_BENCHMARK_MODEL.frame_sections[0];
    const I = ((sec.width ?? 0) * Math.pow(sec.height ?? 0, 3)) / 12;
    expect(I).toBeCloseTo(8e-5, 10);

    const md = buildCalculationReport({
      model: CANTILEVER_BENCHMARK_MODEL,
      unitSystem: "kN_m_C",
      staticResult: {
        load_case_id: "LC1",
        displacements: { "FIXED-END": [0, 0, 0, 0, 0, 0], "FREE-END": [0, 0, -0.045, 0, 0, 0] },
        reactions: { "FIXED-END": [0, 0, 10000, 0, -60000, 0] },
        member_forces: { CANTILEVER: [0, 0, 10000, 0, -60000, 0] },
        member_stations: {
          CANTILEVER: {
            xi: [0, 1],
            x: [0, 6],
            P: [0, 0],
            V2: [0, 0],
            V3: [10000, 10000],
            T: [0, 0],
            M2: [-60000, 0],
            M3: [0, 0],
            disp: [[0, 0, 0], [0, 0, -0.045]],
          },
        },
        max_displacement_m: 0.045,
        max_displacement_joint: "FREE-END",
        model_hash: "abc123def456",
        solver_version: "direct-stiffness-sparse-v1",
        units: "SI",
        equilibrium_residual: 1.2e-15,
        timestamp_utc: "2026-12-23T06:00:00+00:00",
      },
      modalResult: null,
      spectrumResult: null,
      pDeltaResult: null,
      pushoverResult: null,
      steelChecks: [],
      concreteChecks: [],
      provider: "deterministic",
      citations: [],
    });
    expect(md).toContain("abc123def456");
    expect(md).toContain("direct-stiffness-sparse-v1");
    expect(md).toContain("Support Reactions");
    expect(md).toContain("45.00 mm");
    expect(md).toContain("60.00");
  });
});

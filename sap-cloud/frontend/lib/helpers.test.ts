import { describe, expect, it } from "vitest";

import { memberLocalAxes, modelExtent, toThreeArray } from "./geometry";
import { DEFAULT_PORTAL_MODEL } from "./defaultModel";
import { buildCalculationReport } from "./report";
import { display, formatDisp, formatNumber, toSiInput } from "./units";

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
  });
});

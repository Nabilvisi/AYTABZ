import { describe, expect, it } from "vitest";

import { convert, convertTemperature } from "../../shared/unit-conversion";

describe("unit conversion", () => {
  it("round-trips canonical SI values", () => {
    for (const quantity of ["length", "area", "volume", "force", "moment", "stress"] as const) {
      const siValue = quantity === "force" || quantity === "moment" || quantity === "stress" ? 1000 : 1;
      const external = convert(siValue, quantity, "SI", "kN_m_C");
      expect(convert(external, quantity, "kN_m_C", "SI")).toBeCloseTo(siValue, 12);
    }
  });

  it("converts temperature and temperature differences", () => {
    expect(convertTemperature(25, "temperature", "kN_m_C", "SI")).toBeCloseTo(298.15, 12);
    expect(convertTemperature(77, "temperature", "kip_in_F", "kN_m_C")).toBeCloseTo(25, 12);
    expect(convertTemperature(18, "temperature_difference", "kN_m_C", "kip_ft_F")).toBeCloseTo(32.4, 12);
  });

  it("converts metric tonne-force", () => {
    expect(convert(1, "force", "Tonf_m_C", "SI")).toBeCloseTo(9806.65, 12);
  });
});

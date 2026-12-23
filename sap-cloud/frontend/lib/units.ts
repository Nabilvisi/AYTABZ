import { convert, type QuantityKind } from "./unit-conversion";

export type DisplayUnitSystem = "SI" | "kN_m_C" | "kip_ft_F" | "Tonf_m_C";

export const UNIT_SYSTEM_OPTIONS: { value: DisplayUnitSystem; label: string }[] = [
  { value: "SI", label: "SI (N, m)" },
  { value: "kN_m_C", label: "kN_m_C (kN, m)" },
  { value: "kip_ft_F", label: "kip_ft_F (kip, ft)" },
  { value: "Tonf_m_C", label: "Tonf_m_C (tonf, m)" },
];

export const UNIT_LABELS: Record<
  DisplayUnitSystem,
  {
    length: string;
    disp: string;
    force: string;
    moment: string;
    stress: string;
    force_per_length: string;
    force_per_area: string;
    rebar_area: string;
  }
> = {
  SI: {
    length: "m",
    disp: "mm",
    force: "N",
    moment: "N·m",
    stress: "Pa",
    force_per_length: "N/m",
    force_per_area: "Pa",
    rebar_area: "mm²",
  },
  kN_m_C: {
    length: "m",
    disp: "mm",
    force: "kN",
    moment: "kN·m",
    stress: "kN/m²",
    force_per_length: "kN/m",
    force_per_area: "kN/m²",
    rebar_area: "mm²",
  },
  kip_ft_F: {
    length: "ft",
    disp: "in",
    force: "kip",
    moment: "kip·ft",
    stress: "kip/ft²",
    force_per_length: "kip/ft",
    force_per_area: "kip/ft²",
    rebar_area: "in²",
  },
  Tonf_m_C: {
    length: "m",
    disp: "mm",
    force: "tonf",
    moment: "tonf·m",
    stress: "tonf/m²",
    force_per_length: "tonf/m",
    force_per_area: "tonf/m²",
    rebar_area: "mm²",
  },
};

export function formatNumber(value: number): string {
  if (!Number.isFinite(value)) return "--";
  const abs = Math.abs(value);
  if (abs === 0) return "0.000";
  if (abs >= 1e5 || abs < 1e-3) {
    return value.toExponential(3);
  }
  return value.toFixed(3);
}

export function display(
  siValue: number,
  kind: QuantityKind,
  us: DisplayUnitSystem,
): number {
  return convert(siValue, kind, "SI", us);
}

export function formatQuantity(
  siValue: number,
  kind: QuantityKind,
  us: DisplayUnitSystem,
): string {
  return formatNumber(display(siValue, kind, us));
}

export function formatDisp(siMeters: number | undefined, us: DisplayUnitSystem): string {
  if (siMeters === undefined || !Number.isFinite(siMeters)) return "--";
  if (us === "kip_ft_F") {
    const inches = siMeters / 0.0254;
    return `${Math.abs(inches) < 1 ? inches.toFixed(3) : inches.toFixed(2)} in`;
  }
  const mm = siMeters * 1000;
  return `${Math.abs(mm) < 1 ? mm.toFixed(3) : mm.toFixed(2)} mm`;
}

export function formatRebarArea(siM2: number, us: DisplayUnitSystem): string {
  if (!Number.isFinite(siM2)) return "--";
  if (us === "kip_ft_F") {
    return `${(siM2 / (0.0254 * 0.0254)).toFixed(2)} in²`;
  }
  return `${(siM2 * 1e6).toFixed(0)} mm²`;
}

export function toSiInput(
  text: string,
  kind: QuantityKind,
  us: DisplayUnitSystem,
): number | null {
  const trimmed = text.trim();
  if (!trimmed) return null;
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) return null;
  return convert(parsed, kind, us, "SI");
}

import type { FrameSectionPayload } from "./api";

export interface IProfile {
  kind: "I";
  d: number;
  bf: number;
  tf: number;
  tw: number;
}

export interface RectProfile {
  kind: "rect";
  b: number;
  h: number;
}

export interface CircleProfile {
  kind: "circle";
  D: number;
}

export type SectionProfile = IProfile | RectProfile | CircleProfile;

const IN = 0.0254;

// AISC Steel Construction Manual dimensions [d, bf, tf, tw] in inches
const W_SHAPE_INCHES: Record<string, [number, number, number, number]> = {
  W8X18: [8.14, 5.25, 0.33, 0.23],
  W8X24: [7.93, 6.5, 0.4, 0.245],
  W8X31: [8.0, 8.0, 0.435, 0.285],
  W8X48: [8.5, 8.11, 0.685, 0.4],
  W10X22: [10.2, 5.75, 0.36, 0.24],
  W10X33: [9.73, 7.96, 0.435, 0.29],
  W10X49: [10.0, 10.0, 0.56, 0.34],
  W10X60: [10.2, 10.1, 0.68, 0.42],
  W12X26: [12.2, 6.49, 0.38, 0.23],
  W12X40: [11.9, 8.01, 0.515, 0.295],
  W12X53: [12.1, 10.0, 0.575, 0.345],
  W12X65: [12.1, 12.0, 0.605, 0.39],
  W12X79: [12.4, 12.1, 0.735, 0.47],
  W14X30: [13.8, 6.73, 0.385, 0.27],
  W14X48: [13.8, 8.03, 0.595, 0.34],
  W14X61: [13.9, 10.0, 0.645, 0.375],
  W14X68: [14.0, 10.0, 0.72, 0.415],
  W14X90: [14.0, 14.5, 0.71, 0.44],
  W16X36: [15.9, 6.99, 0.43, 0.295],
  W16X57: [16.4, 7.12, 0.715, 0.43],
  W18X40: [17.9, 6.02, 0.525, 0.315],
  W18X50: [18.0, 7.5, 0.57, 0.355],
  W18X76: [18.2, 11.0, 0.68, 0.425],
  W21X44: [20.7, 6.5, 0.45, 0.35],
  W21X62: [21.0, 8.24, 0.615, 0.4],
  W24X55: [23.6, 7.01, 0.505, 0.395],
  W24X68: [23.7, 8.97, 0.585, 0.415],
  W24X84: [24.1, 9.02, 0.77, 0.47],
  W24X104: [24.1, 12.8, 0.75, 0.5],
};

export const W_SHAPE_DESIGNATIONS: string[] = Object.keys(W_SHAPE_INCHES);

export function getSectionProfile(section: FrameSectionPayload | undefined): SectionProfile {
  if (!section) {
    return { kind: "rect", b: 0.2, h: 0.2 };
  }
  if (section.kind === "w_shape") {
    const key = (section.designation ?? section.id).toUpperCase();
    const dims = W_SHAPE_INCHES[key];
    if (dims) {
      return {
        kind: "I",
        d: dims[0] * IN,
        bf: dims[1] * IN,
        tf: dims[2] * IN,
        tw: dims[3] * IN,
      };
    }
    const match = key.match(/^W(\d+)X(\d+)$/);
    if (match) {
      const d = Number(match[1]) * IN;
      return { kind: "I", d, bf: 0.5 * d, tf: 0.04 * d, tw: 0.025 * d };
    }
    return { kind: "rect", b: 0.2, h: 0.2 };
  }
  if (section.kind === "i_shape") {
    const d = section.depth ?? 0.3;
    const bf = section.width ?? 0.18;
    const tw = section.web_thickness ?? 0.01;
    const tf = section.flange_thickness ?? 0.015;
    return { kind: "I", d, bf, tf, tw };
  }
  if (section.kind === "rectangular") {
    return {
      kind: "rect",
      b: section.width ?? 0.2,
      h: section.height ?? 0.2,
    };
  }
  if (section.kind === "circular") {
    return {
      kind: "circle",
      D: section.diameter ?? 0.25,
    };
  }
  return { kind: "rect", b: 0.2, h: 0.2 };
}

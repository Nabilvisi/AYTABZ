export type UnitSystem =
  | "SI"
  | "kN_m_C"
  | "kip_ft_F"
  | "kip_in_F"
  | "Tonf_m_C";

export type Point3D = [number, number, number];
export type DOFRelease = [boolean, boolean, boolean, boolean, boolean, boolean];

export interface Restraint {
  id: string;
  fixed: DOFRelease;
}

export interface Spring {
  id: string;
  stiffness: [number, number, number, number, number, number];
}

export interface RigidDiaphragm {
  id: string;
  master_joint_id: string;
  joint_ids: string[];
  normal_axis?: "X" | "Y" | "Z";
}

export interface Joint {
  id: string;
  position: Point3D;
  restraint_id?: string;
  spring_id?: string;
  diaphragm_id?: string;
  mass?: [number, number, number];
}

export interface Material {
  id: string;
  name: string;
  type: "steel" | "concrete" | "aluminum" | "timber" | "other";
  elastic_modulus: number;
  shear_modulus: number;
  poisson_ratio: number;
  density: number;
  thermal_expansion: number;
}

interface FrameSectionBase {
  id: string;
  material_id: string;
}

export type FrameSection =
  | (FrameSectionBase & {
      kind: "i_shape";
      depth: number;
      width: number;
      webThickness: number;
      flangeThickness: number;
    })
  | (FrameSectionBase & { kind: "w_shape"; designation: string })
  | (FrameSectionBase & { kind: "rectangular"; width: number; height: number })
  | (FrameSectionBase & { kind: "circular"; diameter: number });

export interface AreaSection {
  id: string;
  material_id: string;
  thickness: number;
  type: "shell" | "membrane" | "plate";
}

export interface Frame {
  id: string;
  joint_i_id: string;
  joint_j_id: string;
  section_id: string;
  releases_i?: DOFRelease;
  releases_j?: DOFRelease;
  offset_i?: Point3D;
  offset_j?: Point3D;
}

export interface Area {
  id: string;
  joint_ids: [string, string, string] | [string, string, string, string];
  section_id: string;
}

export interface LoadPattern {
  id: string;
  name: string;
  type: "DEAD" | "LIVE" | "WIND" | "SEISMIC" | "TEMPERATURE" | "OTHER";
  self_weight_multiplier: number;
}

export interface LoadCase {
  id: string;
  name: string;
  type: "linear_static" | "modal" | "response_spectrum" | "time_history";
  load_patterns: Record<string, number>;
}

export interface LoadCombination {
  id: string;
  name: string;
  type: "strength" | "serviceability" | "admissible";
  factors: Record<string, number>;
}

export interface FrameLoad {
  id: string;
  frame_id: string;
  pattern_id: string;
  type: "point" | "distributed" | "temperature";
  direction: "P" | "V2" | "V3" | "T" | "M2" | "M3" | "TEMP";
  relative_positions: number[];
  values: number[];
}

export interface AreaLoad {
  id: string;
  area_id: string;
  pattern_id: string;
  type: "uniform" | "temperature";
  direction: "FZ" | "TEMP";
  value: number;
}

export interface JointLoad {
  id: string;
  joint_id: string;
  pattern_id: string;
  values: [number, number, number, number, number, number];
}

export interface StructuralModel {
  version: string;
  name: string;
  units: UnitSystem;
  materials: Material[];
  frame_sections: FrameSection[];
  area_sections: AreaSection[];
  restraints: Restraint[];
  springs: Spring[];
  diaphragms: RigidDiaphragm[];
  joints: Joint[];
  frames: Frame[];
  areas: Area[];
  load_patterns: LoadPattern[];
  load_cases: LoadCase[];
  combinations: LoadCombination[];
  frame_loads?: FrameLoad[];
  area_loads?: AreaLoad[];
  joint_loads?: JointLoad[];
}

export type UnitSystem =
  | "SI"
  | "kN_m_C"
  | "kip_ft_F"
  | "kip_in_F"
  | "Tonf_m_C";

export interface MaterialPayload {
  id: string;
  name: string;
  type: "steel" | "concrete" | "aluminum" | "timber" | "other" | string;
  elastic_modulus: number;
  shear_modulus: number;
  poisson_ratio: number;
  density: number;
  thermal_expansion?: number;
}

export interface JointPayload {
  id: string;
  position: [number, number, number];
  restraint_id?: string | null;
  spring_id?: string | null;
  diaphragm_id?: string | null;
  mass?: [number, number, number] | null;
}

export interface FrameSectionPayload {
  kind: string;
  id: string;
  material_id: string;
  designation?: string;
  width?: number;
  height?: number;
  depth?: number;
  diameter?: number;
  web_thickness?: number;
  flange_thickness?: number;
}

export interface AreaSectionPayload {
  id: string;
  material_id: string;
  thickness: number;
  type: "shell" | "membrane" | "plate" | string;
}

export interface FramePayload {
  id: string;
  joint_i_id: string;
  joint_j_id: string;
  section_id: string;
  releases_i?: [boolean, boolean, boolean, boolean, boolean, boolean];
  releases_j?: [boolean, boolean, boolean, boolean, boolean, boolean];
  offset_i?: [number, number, number];
  offset_j?: [number, number, number];
}

export interface AreaPayload {
  id: string;
  joint_ids: string[];
  section_id: string;
}

export interface RestraintPayload {
  id: string;
  fixed: [boolean, boolean, boolean, boolean, boolean, boolean];
}

export interface LoadPatternPayload {
  id: string;
  name: string;
  type: "DEAD" | "LIVE" | "WIND" | "SEISMIC" | "TEMPERATURE" | "OTHER" | string;
  self_weight_multiplier: number;
}

export interface LoadCasePayload {
  id: string;
  name: string;
  type: "linear_static" | "modal" | "response_spectrum" | "time_history" | string;
  load_patterns: Record<string, number>;
}

export interface FrameLoadPayload {
  id: string;
  frame_id: string;
  pattern_id: string;
  type: "point" | "distributed" | "temperature" | string;
  direction: "P" | "V2" | "V3" | "T" | "M2" | "M3" | "TEMP" | string;
  relative_positions: number[];
  values: number[];
}

export interface AreaLoadPayload {
  id: string;
  area_id: string;
  pattern_id: string;
  type: "uniform" | "temperature" | string;
  direction: "FZ" | "TEMP" | string;
  value: number;
}

export interface JointLoadPayload {
  id: string;
  joint_id: string;
  pattern_id: string;
  values: [number, number, number, number, number, number];
}

export interface StructuralModelPayload {
  version?: string;
  name: string;
  units: UnitSystem;
  materials?: MaterialPayload[];
  frame_sections: FrameSectionPayload[];
  area_sections?: AreaSectionPayload[];
  restraints: RestraintPayload[];
  joints: JointPayload[];
  frames: FramePayload[];
  areas?: AreaPayload[];
  load_patterns?: LoadPatternPayload[];
  load_cases?: LoadCasePayload[];
  combinations?: Record<string, unknown>[];
  frame_loads?: FrameLoadPayload[];
  area_loads?: AreaLoadPayload[];
  joint_loads?: JointLoadPayload[];
}

export interface MemberStations {
  xi: number[];
  x: number[];
  P: number[];
  V2: number[];
  V3: number[];
  T: number[];
  M2: number[];
  M3: number[];
  disp: [number, number, number][];
}

export interface LinearStaticResult {
  load_case_id: string | null;
  displacements: Record<string, number[]>;
  reactions: Record<string, number[]>;
  member_forces: Record<string, number[]>;
  member_stations: Record<string, MemberStations>;
  max_displacement_m: number;
  max_displacement_joint: string | null;
}

export interface ModalResult {
  frequencies: number[];
  periods: number[];
  participation_ratios: number[];
  mode_shapes: Record<string, number[]>[];
  member_mode_shapes: Record<string, [number, number, number][]>[];
}

export interface SpectrumParameters {
  sds: number;
  sd1: number;
  tl: number;
  r: number;
  ie: number;
}

export interface SpectrumResult {
  periods: number[];
  frequencies: number[];
  participation_ratios: number[];
  pseudo_accelerations: number[];
  srss_base_shear: number;
  parameters?: SpectrumParameters;
}

export interface PDeltaResult {
  converged: boolean;
  iterations: number;
  roof_displacement: number;
  displacements: Record<string, number[]>;
  linear_max_displacement: number;
  amplification: number;
  member_displacements: Record<string, [number, number, number][]>;
}

export interface PushoverResult {
  roof_displacements: number[];
  base_shears: number[];
  converged: boolean;
}

export interface AnalysisSummary {
  max_displacement_m: number;
  max_displacement_joint?: string | null;
  fundamental_frequency_hz: number;
  fundamental_period_s: number;
  member_forces: Record<string, number[]>;
  displacements?: Record<string, number[]>;
  reactions?: Record<string, number[]>;
  member_stations?: Record<string, MemberStations>;
  load_case_id?: string | null;
  modal?: ModalResult;
  p_delta?: PDeltaResult;
}

export interface DesignCheck {
  member_id: string;
  axial_demand: number;
  moment_demand: number;
  capacity: number;
  ratio: number;
  status: "PASS" | "FAIL" | string;
  recommended_section?: string;
}

export interface ConcreteCheck {
  member_id: string;
  required_flexural_steel: number;
  shear_stirrups_spacing: number;
  biaxial_ratio: number;
  status: "PASS" | "FAIL" | string;
  flexure_ratio: number;
  shear_ratio: number;
  phi_mn: number;
  phi_vn: number;
  notes: string[];
}

export interface AgentMessage {
  role: "user" | "assistant";
  content: string;
}

export interface AgentRunResponse {
  message: string;
  model: StructuralModelPayload | null;
  tools_invoked: string[];
  citations: string[];
  analysis_summary: AnalysisSummary | null;
  design_checks: DesignCheck[];
  provider_used: string;
  intent?: string;
}

export interface HealthResponse {
  status: string;
}

export function toAgentHistory(
  entries: Array<{ role: "user" | "assistant" | "error"; content: string }>,
  limit = 10,
): AgentMessage[] {
  const filtered: AgentMessage[] = [];
  for (const entry of entries) {
    if (entry.role === "error") continue;
    const content = entry.content.trim();
    if (!content) continue;
    filtered.push({ role: entry.role, content });
  }
  return filtered.slice(-limit);
}

export function getApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL?.trim();
  const base = configured && configured.length > 0 ? configured : "http://localhost:8000";
  return base.replace(/\/+$/, "");
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  const response = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body?.detail) {
        detail = body.detail;
      }
    } catch {
      // Ignore non-JSON error responses
    }
    throw new Error(`API request failed (${path}): ${detail}`);
  }

  return (await response.json()) as T;
}

export function checkHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health", { method: "GET" });
}

export function runAgentPrompt(params: {
  prompt: string;
  model?: StructuralModelPayload | null;
  selectedMemberId?: string | null;
  history?: AgentMessage[];
}): Promise<AgentRunResponse> {
  return requestJson<AgentRunResponse>("/agent/run", {
    method: "POST",
    body: JSON.stringify({
      prompt: params.prompt,
      model: params.model ?? null,
      selected_member_id: params.selectedMemberId ?? null,
      history: params.history ?? [],
    }),
  });
}

export function exportS2k(
  model: StructuralModelPayload,
  unitSystem: UnitSystem = "SI",
): Promise<{ text: string }> {
  return requestJson<{ text: string }>("/export/s2k", {
    method: "POST",
    body: JSON.stringify({ model, unit_system: unitSystem }),
  });
}

export function importS2k(text: string): Promise<StructuralModelPayload> {
  return requestJson<StructuralModelPayload>("/import/s2k", {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export function runLinearStatic(model: StructuralModelPayload): Promise<LinearStaticResult> {
  return requestJson<LinearStaticResult>("/analysis/linear-static", {
    method: "POST",
    body: JSON.stringify({ model }),
  });
}

export function runModalAnalysis(
  model: StructuralModelPayload,
  maxModes = 6,
): Promise<ModalResult> {
  return requestJson<ModalResult>("/analysis/modal", {
    method: "POST",
    body: JSON.stringify({ model, max_modes: maxModes }),
  });
}

export function runSpectrumAnalysis(
  model: StructuralModelPayload,
  options: { parameters?: SpectrumParameters; spectrum?: number[] },
): Promise<SpectrumResult> {
  return requestJson<SpectrumResult>("/analysis/spectrum", {
    method: "POST",
    body: JSON.stringify({
      model,
      ...(options.parameters ? { parameters: options.parameters } : {}),
      ...(options.spectrum ? { spectrum: options.spectrum } : {}),
    }),
  });
}

export function runPDelta(
  model: StructuralModelPayload,
  loadFactor = 1.0,
): Promise<PDeltaResult> {
  return requestJson<PDeltaResult>("/analysis/p-delta", {
    method: "POST",
    body: JSON.stringify({ model, load_factor: loadFactor }),
  });
}

export function runPushover(
  model: StructuralModelPayload,
  steps = 20,
): Promise<PushoverResult> {
  return requestJson<PushoverResult>("/analysis/pushover", {
    method: "POST",
    body: JSON.stringify({ model, steps }),
  });
}

export function runSteelCheck(params: {
  member_id: string;
  axial_demand: number;
  moment_demand: number;
  designation?: string;
  fy_mpa?: number;
}): Promise<DesignCheck> {
  return requestJson<DesignCheck>("/design/steel", {
    method: "POST",
    body: JSON.stringify(params),
  });
}

export function runConcreteDesign(params: {
  member_id: string;
  width: number;
  depth: number;
  factored_moment: number;
  factored_shear: number;
  fy_mpa?: number;
  fc_mpa?: number;
}): Promise<ConcreteCheck> {
  return requestJson<ConcreteCheck>("/design/concrete", {
    method: "POST",
    body: JSON.stringify(params),
  });
}

export function envelopeDemandsFromStations(
  stations: Record<string, MemberStations>,
): Record<string, { axial: number; moment: number; shear: number }> {
  const out: Record<string, { axial: number; moment: number; shear: number }> = {};
  for (const [fid, st] of Object.entries(stations)) {
    let axial = 0;
    for (const p of st.P) {
      if (Math.abs(p) > Math.abs(axial)) axial = p;
    }
    let moment = 0;
    for (let i = 0; i < st.M2.length; i += 1) {
      const m = Math.max(Math.abs(st.M2[i] ?? 0), Math.abs(st.M3[i] ?? 0));
      if (m > moment) moment = m;
    }
    let shear = 0;
    for (let i = 0; i < st.V2.length; i += 1) {
      const v = Math.max(Math.abs(st.V2[i] ?? 0), Math.abs(st.V3[i] ?? 0));
      if (v > shear) shear = v;
    }
    out[fid] = { axial, moment, shear };
  }
  return out;
}

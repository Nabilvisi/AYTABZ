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

export interface CombinationPayload {
  id: string;
  name?: string;
  factors: Record<string, number>;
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
  combinations?: CombinationPayload[];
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

export interface StaticResultData {
  displacements: Record<string, number[]>;
  reactions: Record<string, number[]>;
  member_forces: Record<string, number[]>;
  member_stations: Record<string, MemberStations>;
  area_stresses?: Record<string, Record<string, number>>;
  equilibrium_residual?: number;
}

export interface LinearStaticResult {
  load_case_id: string | null;
  case_results?: Record<string, StaticResultData>;
  combinations?: Record<string, StaticResultData>;
  governing_envelope?: Record<string, Record<string, number | string>>;
  story_drifts?: Array<{ story: number; elevation_m: number; height_m: number; drift_ratio: number; limit: number; status: string }>;
  area_stresses?: Record<string, Record<string, number>>;
  displacements: Record<string, number[]>;
  reactions: Record<string, number[]>;
  member_forces: Record<string, number[]>;
  member_stations: Record<string, MemberStations>;
  max_displacement_m: number;
  max_displacement_joint: string | null;
  model_hash?: string;
  solver_version?: string;
  units?: string;
  equilibrium_residual?: number;
  timestamp_utc?: string;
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
  combination_method?: "SRSS" | "CQC";
  damping_ratio?: number;
}

export interface SpectrumResult {
  periods: number[];
  frequencies: number[];
  participation_ratios: number[];
  pseudo_accelerations: number[];
  srss_base_shear: number;
  base_shear?: number;
  combination_method?: "SRSS" | "CQC";
  damping_ratio?: number;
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

export interface TimeHistoryResult {
  times: number[];
  monitored_joint_id: string;
  monitored_dof: number;
  displacement_history: number[];
  velocity_history: number[];
  acceleration_history: number[];
  base_shear_history: number[];
  peak_displacement_m: number;
  peak_acceleration_mps2: number;
  peak_base_shear_n: number;
  residual_displacement_m: number;
  max_energy_balance_error: number;
  damping_model: string;
  alpha_m: number;
  beta_k: number;
  alpha_os?: number | null;
  alpha_alt?: number | null;
  method: string;
  solver_version: string;
  mass_formulation: string;
  units: string;
  model_hash: string;
  timestamp_utc: string;
  energy_summary?: Record<string, number>;
}

export interface SteadyStateResult {
  frequencies_hz: number[];
  magnitudes: number[];
  phases_rad: number[];
  resonance_frequency_hz: number;
  peak_magnitude: number;
  monitored_joint_id: string;
  monitored_dof: number;
  damping_ratio: number;
  solver_version: string;
  units: string;
  model_hash: string;
  timestamp_utc: string;
}

export interface PSDResult {
  frequencies_hz: number[];
  input_psd: number[];
  output_psd: number[];
  rms_response: number;
  peak_psd_frequency_hz: number;
  monitored_joint_id: string;
  monitored_dof: number;
  damping_ratio: number;
  solver_version: string;
  units: string;
  model_hash: string;
  timestamp_utc: string;
}

export interface SniSeismicStoryResult {
  story: number;
  weight_kn: number;
  height_m: number;
  cumulative_height_m: number;
  force_kn: number;
  story_shear_kn: number;
}

export interface SniSeismicResult {
  code_name: string;
  code_edition: string;
  total_height_m: number;
  total_weight_kn: number;
  approximate_period_s: number;
  cs_raw: number;
  cs_max: number;
  cs_min: number;
  cs_governing: number;
  base_shear_kn: number;
  k_exponent: number;
  governing_clause: string;
  stories: SniSeismicStoryResult[];
  warnings: string[];
  calculation_trace: string[];
  timestamp_utc: string;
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
  axial_ratio?: number;
  moment_ratio?: number;
  shear_ratio?: number;
  governing_equation?: string;
  phi_pn?: number;
  phi_mn?: number;
  phi_vn?: number;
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

export function runTimeHistory(
  model: StructuralModelPayload,
  options: { dt?: number; duration_s?: number; damping_ratio?: number; method?: "newmark" | "hht"; alpha_os?: number },
): Promise<TimeHistoryResult> {
  const endpoint = options.method === "hht" ? "/analysis/hht-alpha" : "/analysis/time-history";
  return requestJson<TimeHistoryResult>(endpoint, {
    method: "POST",
    body: JSON.stringify({
      model,
      dt: options.dt ?? 0.01,
      duration_s: options.duration_s ?? 2.0,
      damping_ratio: options.damping_ratio ?? 0.05,
      ...(options.method === "hht" ? { alpha_os: options.alpha_os ?? 0.9 } : {}),
    }),
  });
}

export function runSteadyStateFrf(
  model: StructuralModelPayload,
  options: { freq_min_hz?: number; freq_max_hz?: number; n_points?: number; damping_ratio?: number; force_amplitude?: number },
): Promise<SteadyStateResult> {
  return requestJson<SteadyStateResult>("/analysis/steady-state", {
    method: "POST",
    body: JSON.stringify({
      model,
      freq_min_hz: options.freq_min_hz ?? 0.2,
      freq_max_hz: options.freq_max_hz ?? 15.0,
      n_points: options.n_points ?? 80,
      damping_ratio: options.damping_ratio ?? 0.05,
      force_amplitude: options.force_amplitude ?? 1000.0,
    }),
  });
}

export function runPsdAnalysis(
  model: StructuralModelPayload,
  options: { freq_min_hz?: number; freq_max_hz?: number; n_points?: number; input_psd_value?: number; damping_ratio?: number },
): Promise<PSDResult> {
  return requestJson<PSDResult>("/analysis/psd", {
    method: "POST",
    body: JSON.stringify({
      model,
      freq_min_hz: options.freq_min_hz ?? 0.2,
      freq_max_hz: options.freq_max_hz ?? 15.0,
      n_points: options.n_points ?? 80,
      input_psd_value: options.input_psd_value ?? 1000.0,
      damping_ratio: options.damping_ratio ?? 0.05,
    }),
  });
}

export interface SniDesignTrace {
  member_id: string;
  load_combination: string;
  code_name: string;
  code_edition: string;
  limit_state: string;
  demand: number;
  capacity: number;
  utilization_ratio: number;
  status: string;
  governing_clause: string;
  warnings: string[];
  calculation_trace: string[];
}

export function runSniSeismic(params: {
  story_weights_kn: number[];
  story_heights_m: number[];
  sds: number;
  sd1: number;
  r_factor: number;
  ie_factor?: number;
  ct?: number;
  x_exp?: number;
  tl_s?: number;
}): Promise<SniSeismicResult> {
  return requestJson<SniSeismicResult>("/design/sni/seismic", {
    method: "POST",
    body: JSON.stringify(params),
  });
}

export function runSniConcreteBeam(params: {
  member_id: string;
  width_m: number;
  depth_m: number;
  factored_moment_knm: number;
  factored_shear_kn: number;
  fc_mpa?: number;
  fy_mpa?: number;
}): Promise<SniDesignTrace> {
  return requestJson<SniDesignTrace>("/design/sni/concrete-beam", {
    method: "POST",
    body: JSON.stringify(params),
  });
}

export function runSniSeismicSteel(params: {
  member_id: string;
  designation: string;
  ductility_class?: string;
  fy_mpa?: number;
  sum_mpc_knm?: number;
  sum_mpb_knm?: number;
}): Promise<SniDesignTrace> {
  return requestJson<SniDesignTrace>("/design/sni/seismic-steel", {
    method: "POST",
    body: JSON.stringify(params),
  });
}

export function importIfc(text: string): Promise<StructuralModelPayload> {
  return requestJson<StructuralModelPayload>("/import/ifc", {
    method: "POST",
    body: JSON.stringify({ text }),
  });
}

export function exportIfc(model: StructuralModelPayload): Promise<{ text: string }> {
  return requestJson<{ text: string }>("/export/ifc", {
    method: "POST",
    body: JSON.stringify({ model }),
  });
}

export interface ModelVersionRecord {
  version_id: string;
  project_id: string;
  tenant_id: string;
  model_hash: string;
  author: string;
  role: string;
  change_summary: string;
  created_at_utc: string;
}

export interface ApprovalRecord {
  approval_id: string;
  model_version_id: string;
  reviewer_id: string;
  reviewer_role: string;
  professional_auth: string;
  code_editions: string[];
  decision: string;
  notes: string;
  created_at_utc: string;
}

export function commitModelVersion(
  projectId: string,
  model: StructuralModelPayload,
  changeSummary: string,
  role = "modeler",
): Promise<ModelVersionRecord> {
  return requestJson<ModelVersionRecord>(`/v1/models/${projectId}/versions`, {
    method: "POST",
    headers: { "X-User-Id": "studio-user", "X-User-Role": role },
    body: JSON.stringify({ model, change_summary: changeSummary, source: "studio-ui" }),
  });
}

export function listModelVersions(projectId: string): Promise<{ versions: ModelVersionRecord[] }> {
  return requestJson<{ versions: ModelVersionRecord[] }>(`/v1/models/${projectId}/versions`);
}

export function createApproval(params: {
  model_version_id: string;
  professional_auth: string;
  code_editions: string[];
  decision: string;
  notes?: string;
  role?: string;
}): Promise<ApprovalRecord> {
  return requestJson<ApprovalRecord>("/v1/approvals", {
    method: "POST",
    headers: { "X-User-Id": "studio-reviewer", "X-User-Role": params.role ?? "approver" },
    body: JSON.stringify({
      model_version_id: params.model_version_id,
      professional_auth: params.professional_auth,
      code_editions: params.code_editions,
      decision: params.decision,
      notes: params.notes ?? "",
    }),
  });
}

export function listApprovals(): Promise<{ approvals: ApprovalRecord[] }> {
  return requestJson<{ approvals: ApprovalRecord[] }>("/v1/approvals");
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

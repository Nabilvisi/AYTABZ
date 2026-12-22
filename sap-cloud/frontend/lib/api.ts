export type UnitSystem =
  | "SI"
  | "kN_m_C"
  | "kip_ft_F"
  | "kip_in_F"
  | "Tonf_m_C";

export interface JointPayload {
  id: string;
  position: [number, number, number];
  restraint_id?: string | null;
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
}

export interface FramePayload {
  id: string;
  joint_i_id: string;
  joint_j_id: string;
  section_id: string;
}

export interface RestraintPayload {
  id: string;
  fixed: [boolean, boolean, boolean, boolean, boolean, boolean];
}

export interface StructuralModelPayload {
  version?: string;
  name: string;
  units: UnitSystem;
  materials?: Record<string, unknown>[];
  frame_sections: FrameSectionPayload[];
  area_sections?: Record<string, unknown>[];
  restraints: RestraintPayload[];
  joints: JointPayload[];
  frames: FramePayload[];
  areas?: Record<string, unknown>[];
  load_patterns?: Record<string, unknown>[];
  load_cases?: Record<string, unknown>[];
  combinations?: Record<string, unknown>[];
  frame_loads?: Record<string, unknown>[];
  area_loads?: Record<string, unknown>[];
}

export interface AnalysisSummary {
  max_displacement_m: number;
  fundamental_frequency_hz: number;
  fundamental_period_s: number;
  member_forces: Record<string, number[]>;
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

export interface AgentRunResponse {
  message: string;
  model: StructuralModelPayload | null;
  tools_invoked: string[];
  citations: string[];
  analysis_summary: AnalysisSummary | null;
  design_checks: DesignCheck[];
  provider_used: string;
}

export interface HealthResponse {
  status: string;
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
}): Promise<AgentRunResponse> {
  return requestJson<AgentRunResponse>("/agent/run", {
    method: "POST",
    body: JSON.stringify({
      prompt: params.prompt,
      model: params.model ?? null,
      selected_member_id: params.selectedMemberId ?? null,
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

export function runModalAnalysis(
  model: StructuralModelPayload,
): Promise<{ frequencies: number[]; periods: number[]; participation_ratios: number[] }> {
  return requestJson("/analysis/modal", {
    method: "POST",
    body: JSON.stringify({ model }),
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

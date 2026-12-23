"use client";

import dynamic from "next/dynamic";
import { type ChangeEvent, useEffect, useMemo, useRef, useState } from "react";

import {
  type AnalysisSummary,
  type ApprovalRecord,
  checkHealth,
  commitModelVersion,
  type ConcreteCheck,
  createApproval,
  type DesignCheck,
  exportIfc,
  exportS2k,
  getApiBaseUrl,
  importIfc,
  importS2k,
  type LinearStaticResult,
  listApprovals,
  listModelVersions,
  type ModalResult,
  type ModelVersionRecord,
  type PDeltaResult,
  type PSDResult,
  type PushoverResult,
  runAgentPrompt,
  type SniSeismicResult,
  type SpectrumResult,
  type StaticResultData,
  type SteadyStateResult,
  type StructuralModelPayload,
  type TimeHistoryResult,
  toAgentHistory,
} from "../lib/api";
import { DEFAULT_PORTAL_MODEL, MODEL_PRESETS, type ModelPresetId } from "../lib/defaultModel";
import { buildCalculationReport } from "../lib/report";
import {
  type DisplayUnitSystem,
  formatDisp,
  formatQuantity,
  UNIT_LABELS,
  UNIT_SYSTEM_OPTIONS,
} from "../lib/units";
import AnalysisPanel from "./components/AnalysisPanel";
import DatabaseTables from "./components/DatabaseTables";
import ReportView from "./components/ReportView";

const StructuralViewport = dynamic(() => import("./StructuralViewport"), { ssr: false });

export type VizMode = "model" | "deformed" | "mode" | "forces" | "shell-stress";
export type ForceComponent = "BMD" | "SFD" | "AFD";
export type ShellStressComponent = "von_mises_top" | "von_mises_bottom";

interface ChatEntry {
  role: "user" | "assistant" | "error";
  content: string;
  meta?: string;
}

const QUICK_PROMPTS = [
  "Create a 2 story 3 bay frame with 6 m bays and 3.5 m story height",
  "ganti B1 ke W14X68",
  "ubah beban jadi 25 kN/m",
  "apa itu D/C ratio?",
  "explain mode 1",
];

const MUTATING_TOOLS = new Set([
  "create_model_from_spec",
  "import_s2k",
  "modify_members",
  "update_loads",
  "modify_geometry",
]);

function formatFreq(value: number | undefined): string {
  if (value === undefined || value <= 0) return "--";
  return `${value.toFixed(2)} Hz`;
}

function formatPeriod(value: number | undefined): string {
  if (value === undefined || value <= 0) return "--";
  return `${value.toFixed(3)} s`;
}

export default function HomePage() {
  const [model, setModel] = useState<StructuralModelPayload>(DEFAULT_PORTAL_MODEL);
  const [presetId, setPresetId] = useState<ModelPresetId>("portal");
  const [past, setPast] = useState<StructuralModelPayload[]>([]);
  const [future, setFuture] = useState<StructuralModelPayload[]>([]);
  const [unitSystem, setUnitSystem] = useState<DisplayUnitSystem>("SI");
  const [selected, setSelected] = useState("B1");

  // Solver results
  const [analysisSummary, setAnalysisSummary] = useState<AnalysisSummary | null>(null);
  const [staticResult, setStaticResult] = useState<LinearStaticResult | null>(null);
  const [modalResult, setModalResult] = useState<ModalResult | null>(null);
  const [spectrumResult, setSpectrumResult] = useState<SpectrumResult | null>(null);
  const [pDeltaResult, setPDeltaResult] = useState<PDeltaResult | null>(null);
  const [pushoverResult, setPushoverResult] = useState<PushoverResult | null>(null);
  const [timeHistoryResult, setTimeHistoryResult] = useState<TimeHistoryResult | null>(null);
  const [frfResult, setFrfResult] = useState<SteadyStateResult | null>(null);
  const [psdResult, setPsdResult] = useState<PSDResult | null>(null);
  const [sniSeismicResult, setSniSeismicResult] = useState<SniSeismicResult | null>(null);
  const [designChecksList, setDesignChecksList] = useState<DesignCheck[]>([]);
  const [concreteChecks, setConcreteChecks] = useState<ConcreteCheck[]>([]);

  // Viewport controls
  const [vizMode, setVizMode] = useState<VizMode>("model");
  const [forceComponent, setForceComponent] = useState<ForceComponent>("BMD");
  const [showLoads, setShowLoads] = useState(true);
  const [animate, setAnimate] = useState(true);
  const [deformationScale, setDeformationScale] = useState(1.0);
  const [selectedModeIdx, setSelectedModeIdx] = useState(0);
  const [deformedSource, setDeformedSource] = useState<"linear" | "pdelta">("linear");
  const [selectedResultKey, setSelectedResultKey] = useState("");
  const [shellStressComponent, setShellStressComponent] = useState<ShellStressComponent>("von_mises_top");

  // UI state
  const [dockTab, setDockTab] = useState<"tables" | "analysis">("tables");
  const [notice, setNotice] = useState<string | null>(null);
  const [reportOpen, setReportOpen] = useState(false);
  const [govOpen, setGovOpen] = useState(false);
  const [versions, setVersions] = useState<ModelVersionRecord[]>([]);
  const [approvals, setApprovals] = useState<ApprovalRecord[]>([]);
  const [commitSummary, setCommitSummary] = useState("Milestone snapshot");
  const [govStatus, setGovStatus] = useState<string | null>(null);

  // Chat state
  const [chat, setChat] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [apiStatus, setApiStatus] = useState<"checking" | "online" | "offline">("checking");
  const [lastProvider, setLastProvider] = useState<string>("deterministic");
  const [lastCitations, setLastCitations] = useState<string[]>([]);
  const [chatHistory, setChatHistory] = useState<ChatEntry[]>([
    {
      role: "assistant",
      content:
        "Connected studio ready. Edit the default portal frame directly, run advanced analyses in the bottom dock, or chat in English / Indonesian (e.g. \"ganti B1 ke W14X68\", \"buat portal 3 lantai 2 bay\", \"apa itu D/C ratio?\").",
    },
  ]);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const ifcInputRef = useRef<HTMLInputElement | null>(null);
  const apiBaseUrl = useMemo(() => getApiBaseUrl(), []);

  useEffect(() => {
    let active = true;
    checkHealth()
      .then(() => {
        if (active) setApiStatus("online");
      })
      .catch(() => {
        if (active) setApiStatus("offline");
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const mod = event.ctrlKey || event.metaKey;
      if (!mod) return;
      if (event.key.toLowerCase() === "z") {
        event.preventDefault();
        if (event.shiftKey) redoModel();
        else undoModel();
      } else if (event.key.toLowerCase() === "y" && event.ctrlKey) {
        event.preventDefault();
        redoModel();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  function clearAllResults() {
    setAnalysisSummary(null);
    setStaticResult(null);
    setModalResult(null);
    setSpectrumResult(null);
    setPDeltaResult(null);
    setPushoverResult(null);
    setTimeHistoryResult(null);
    setFrfResult(null);
    setPsdResult(null);
    setDesignChecksList([]);
    setConcreteChecks([]);
    setVizMode("model");
    setSelectedModeIdx(0);
    setSelectedResultKey("");
  }

  function commitModel(next: StructuralModelPayload) {
    setPast((items) => [...items.slice(-29), model]);
    setFuture([]);
    setModel(next);
  }

  function undoModel() {
    if (!past.length) return;
    const previous = past[past.length - 1];
    setPast((items) => items.slice(0, -1));
    setFuture((items) => [model, ...items].slice(0, 30));
    setModel(previous);
    clearAllResults();
  }

  function redoModel() {
    if (!future.length) return;
    const next = future[0];
    setFuture((items) => items.slice(1));
    setPast((items) => [...items.slice(-29), model]);
    setModel(next);
    clearAllResults();
  }

  function handleModelEdit(next: StructuralModelPayload) {
    commitModel(next);
    clearAllResults();
    setNotice("Model edited — solver results cleared; re-run analysis.");
  }

  function handlePresetChange(nextId: ModelPresetId) {
    const preset = MODEL_PRESETS[nextId];
    setPresetId(nextId);
    commitModel(preset.model);
    setSelected(preset.defaultSelected);
    clearAllResults();
    setNotice(`Loaded preset: ${preset.label} — run analysis to compute results.`);
  }

  const designChecksById = useMemo(() => {
    const map: Record<string, DesignCheck> = {};
    for (const check of designChecksList) {
      map[check.member_id] = check;
    }
    return map;
  }, [designChecksList]);

  const resultOptions = useMemo(() => {
    if (!staticResult) return [];
    const cases = Object.keys(staticResult.case_results ?? {}).map((id) => ({
      key: `case:${id}`,
      label: `Case: ${model.load_cases?.find((loadCase) => loadCase.id === id)?.name ?? id}`,
    }));
    const combinations = Object.keys(staticResult.combinations ?? {}).map((id) => ({
      key: `combo:${id}`,
      label: `Combo: ${model.combinations?.find((combo) => combo.id === id)?.name ?? id}`,
    }));
    return [...cases, ...combinations];
  }, [model.combinations, model.load_cases, staticResult]);

  const defaultResultKey = staticResult?.load_case_id
    ? `case:${staticResult.load_case_id}`
    : resultOptions[0]?.key ?? "";
  const activeResultKey = resultOptions.some((option) => option.key === selectedResultKey)
    ? selectedResultKey
    : defaultResultKey;
  const activeStaticResult: StaticResultData | LinearStaticResult | null = useMemo(() => {
    if (!staticResult) return null;
    if (activeResultKey.startsWith("case:")) {
      return staticResult.case_results?.[activeResultKey.slice(5)] ?? staticResult;
    }
    if (activeResultKey.startsWith("combo:")) {
      return staticResult.combinations?.[activeResultKey.slice(6)] ?? staticResult;
    }
    return staticResult;
  }, [activeResultKey, staticResult]);

  const displayMaxDisp =
    staticResult?.max_displacement_m ?? analysisSummary?.max_displacement_m;
  const displayF1 =
    modalResult?.frequencies[0] ?? analysisSummary?.fundamental_frequency_hz;
  const displayT1 =
    modalResult?.periods[0] ?? analysisSummary?.fundamental_period_s;

  const hasLinearDisp = Boolean(staticResult?.displacements || analysisSummary?.displacements);
  const hasPDeltaDisp = Boolean(pDeltaResult?.displacements && Object.keys(pDeltaResult.displacements).length > 0);
  const hasDeformedData = hasLinearDisp || hasPDeltaDisp;
  const hasModeData = Boolean(modalResult?.mode_shapes && modalResult.mode_shapes.length > 0);
  const activeStations = activeStaticResult?.member_stations ?? analysisSummary?.member_stations ?? null;
  const activeAreaStresses = activeStaticResult?.area_stresses ?? staticResult?.area_stresses ?? null;
  const hasShellStress = Boolean(activeAreaStresses && Object.keys(activeAreaStresses).length > 0);
  const hasForceData = Boolean(activeStations && Object.keys(activeStations).length > 0);

  const forceLegendMax = useMemo(() => {
    if (!activeStations || vizMode !== "forces") return null;
    let maxVal = 0;
    for (const st of Object.values(activeStations)) {
      const arrays =
        forceComponent === "BMD"
          ? [st.M2, st.M3]
          : forceComponent === "SFD"
            ? [st.V2, st.V3]
            : [st.P];
      for (const arr of arrays) {
        for (const v of arr) {
          if (Math.abs(v) > maxVal) maxVal = Math.abs(v);
        }
      }
    }
    const u = UNIT_LABELS[unitSystem];
    if (forceComponent === "BMD") {
      return `max |M| = ${formatQuantity(maxVal, "moment", unitSystem)} ${u.moment}`;
    }
    if (forceComponent === "SFD") {
      return `max |V| = ${formatQuantity(maxVal, "force", unitSystem)} ${u.force}`;
    }
    return `max |P| = ${formatQuantity(maxVal, "force", unitSystem)} ${u.force}`;
  }, [activeStations, vizMode, forceComponent, unitSystem]);

  const shellStressLegend = useMemo(() => {
    if (!activeAreaStresses || vizMode !== "shell-stress") return null;
    const maxStress = Math.max(
      0,
      ...Object.values(activeAreaStresses).map((stress) => Math.abs(stress[shellStressComponent] ?? 0)),
    );
    return `max ${shellStressComponent.replaceAll("_", " ")} = ${(maxStress / 1e6).toFixed(2)} MPa`;
  }, [activeAreaStresses, shellStressComponent, vizMode]);

  const activeDisplacements = useMemo(() => {
    if (deformedSource === "pdelta" && pDeltaResult?.displacements) {
      return pDeltaResult.displacements;
    }
    return activeStaticResult?.displacements ?? analysisSummary?.displacements ?? null;
  }, [deformedSource, pDeltaResult, activeStaticResult, analysisSummary]);

  const activeMemberDisplacements = useMemo(() => {
    if (deformedSource === "pdelta" && pDeltaResult?.member_displacements) {
      return pDeltaResult.member_displacements;
    }
    if (!activeStations) return null;
    const out: Record<string, [number, number, number][]> = {};
    for (const [fid, st] of Object.entries(activeStations)) {
      out[fid] = st.disp;
    }
    return out;
  }, [deformedSource, pDeltaResult, activeStations]);

  const activeModeShape = modalResult?.mode_shapes[selectedModeIdx] ?? null;
  const activeMemberModeShape = modalResult?.member_mode_shapes[selectedModeIdx] ?? null;
  const selectedFrame = model.frames.find((frame) => frame.id === selected);
  const selectedArea = model.areas?.find((area) => area.id === selected);
  const selectedStation = activeStations?.[selected];
  const selectedSection = selectedFrame
    ? model.frame_sections.find((section) => section.id === selectedFrame.section_id)
    : undefined;
  const selectedMoment = selectedStation
    ? Math.max(...selectedStation.M2.map(Math.abs), ...selectedStation.M3.map(Math.abs), 0)
    : 0;
  const selectedShear = selectedStation
    ? Math.max(...selectedStation.V2.map(Math.abs), ...selectedStation.V3.map(Math.abs), 0)
    : 0;
  const selectedAreaStress = selectedArea ? activeAreaStresses?.[selectedArea.id] : undefined;

  async function submitPrompt(promptText: string) {
    const trimmed = promptText.trim();
    if (!trimmed || isLoading) return;

    // Capture history BEFORE appending the current user message
    const historyPayload = toAgentHistory(chatHistory, 10);

    setChat("");
    setIsLoading(true);
    setNotice(null);
    setChatHistory((history) => [...history, { role: "user", content: trimmed }]);

    try {
      const response = await runAgentPrompt({
        prompt: trimmed,
        model,
        selectedMemberId: selected,
        history: historyPayload,
      });

      const mutated = response.tools_invoked.some((t) => MUTATING_TOOLS.has(t));
      if (mutated) {
        clearAllResults();
      }

      if (response.model) {
        commitModel(response.model);
        if (!response.model.frames.some((frame) => frame.id === selected) && response.model.frames[0]) {
          setSelected(response.model.frames[0].id);
        }
      }

      if (response.analysis_summary) {
        const s = response.analysis_summary;
        setAnalysisSummary(s);
        if (s.displacements && s.member_stations) {
          setStaticResult({
            load_case_id: s.load_case_id ?? null,
            displacements: s.displacements,
            reactions: s.reactions ?? {},
            member_forces: s.member_forces,
            member_stations: s.member_stations,
            max_displacement_m: s.max_displacement_m,
            max_displacement_joint: s.max_displacement_joint ?? null,
          });
        }
        if (s.modal && s.modal.mode_shapes && s.modal.mode_shapes.length > 0) {
          setModalResult(s.modal);
        }
        if (s.p_delta) {
          setPDeltaResult(s.p_delta);
        }
      }

      if (response.design_checks.length > 0) {
        setDesignChecksList(response.design_checks);
      }

      setLastProvider(response.provider_used);
      setLastCitations(response.citations);
      setApiStatus("online");

      const toolSummary = response.tools_invoked.length
        ? `tools: ${response.tools_invoked.join(", ")}`
        : "no solver tools invoked";
      setChatHistory((history) => [
        ...history,
        {
          role: "assistant",
          content: response.message,
          meta: `${response.provider_used} | ${toolSummary}`,
        },
      ]);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Failed to reach backend API.";
      setApiStatus("offline");
      setChatHistory((history) => [
        ...history,
        {
          role: "error",
          content: message,
          meta: `API: ${apiBaseUrl}`,
        },
      ]);
    } finally {
      setIsLoading(false);
    }
  }

  async function handleExportS2k() {
    try {
      const { text } = await exportS2k(model, unitSystem);
      const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `sap-cloud-model-${unitSystem}.s2k`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Failed to export .s2k file.";
      setChatHistory((history) => [...history, { role: "error", content: message }]);
    }
  }

  async function handleImportS2k(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const imported = await importS2k(text);
      commitModel(imported);
      clearAllResults();
      setNotice(null);
      if (imported.frames[0]) {
        setSelected(imported.frames[0].id);
      }
      setApiStatus("online");
      setChatHistory((history) => [
        ...history,
        {
          role: "assistant",
          content: `Imported '${imported.name}' (${imported.joints.length} joints, ${imported.frames.length} frames) from ${file.name}. Run analysis to compute verified forces and D/C ratios.`,
          meta: "import_s2k",
        },
      ]);
    } catch (error) {
      const message = error instanceof Error ? error.message : "Failed to import .s2k file.";
      setChatHistory((history) => [...history, { role: "error", content: message }]);
    } finally {
      event.target.value = "";
    }
  }

  const reportMarkdown = useMemo(
    () =>
      buildCalculationReport({
        model,
        unitSystem,
        staticResult,
        modalResult,
        spectrumResult,
        pDeltaResult,
        pushoverResult,
        timeHistoryResult,
        frfResult,
        psdResult,
        sniSeismicResult,
        steelChecks: designChecksList,
        concreteChecks,
        provider: lastProvider,
        citations: lastCitations,
      }),
    [
      model,
      unitSystem,
      staticResult,
      modalResult,
      spectrumResult,
      pDeltaResult,
      pushoverResult,
      timeHistoryResult,
      frfResult,
      psdResult,
      sniSeismicResult,
      designChecksList,
      concreteChecks,
      lastProvider,
      lastCitations,
    ],
  );

  function handleExportMarkdownReport() {
    const blob = new Blob([reportMarkdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "sap-cloud-calculation-report.md";
    anchor.click();
    URL.revokeObjectURL(url);
  }

  async function handleExportIfc() {
    try {
      const { text } = await exportIfc(model);
      const blob = new Blob([text], { type: "application/x-step;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "sap-cloud-model.ifc";
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Failed to export .ifc file.");
    }
  }

  async function handleImportIfc(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const text = await file.text();
      const imported = await importIfc(text);
      commitModel(imported);
      clearAllResults();
      if (imported.frames[0]) setSelected(imported.frames[0].id);
      setNotice(`Imported IFC4 '${imported.name}' (${imported.joints.length} joints, ${imported.frames.length} frames).`);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Failed to import .ifc file.");
    } finally {
      event.target.value = "";
    }
  }

  async function openGovernanceModal() {
    setGovOpen(true);
    setGovStatus(null);
    try {
      const [vRes, aRes] = await Promise.all([listModelVersions("default"), listApprovals()]);
      setVersions(vRes.versions);
      setApprovals(aRes.approvals);
    } catch (error) {
      setGovStatus(error instanceof Error ? error.message : "Failed to load versions.");
    }
  }

  async function handleCommitVersion() {
    setGovStatus(null);
    try {
      const rec = await commitModelVersion("default", model, commitSummary || "Studio commit");
      setVersions((prev) => [rec, ...prev]);
      setGovStatus(`Committed immutable version ${rec.version_id.slice(0, 8)}… (hash ${rec.model_hash.slice(0, 12)}…)`);
    } catch (error) {
      setGovStatus(error instanceof Error ? error.message : "Commit failed.");
    }
  }

  async function handleApproveLatest() {
    if (!versions.length) {
      setGovStatus("Commit a model version first before approving.");
      return;
    }
    setGovStatus(null);
    try {
      const appRec = await createApproval({
        model_version_id: versions[0].version_id,
        professional_auth: "SKA-UTAMA-001",
        code_editions: ["SNI 1726:2019", "SNI 1729:2020", "SNI 2847:2019"],
        decision: "APPROVED",
        notes: "Approved from Studio Governance panel",
        role: "approver",
      });
      setApprovals((prev) => [appRec, ...prev]);
      setGovStatus(`Approved version ${versions[0].version_id.slice(0, 8)}… by ${appRec.reviewer_role}.`);
    } catch (error) {
      setGovStatus(error instanceof Error ? error.message : "Approval failed.");
    }
  }

  return (
    <>
      <main className="studio-shell">
        <header className="top-bar">
          <div className="top-bar-brand">
            <h1 className="brand-title">SAP Cloud</h1>
            <span className="brand-subtitle">Structural Analysis &amp; AI Design Studio</span>
          </div>

          <div className="top-bar-controls">
            <label className="unit-switcher">
              <span className="unit-label">Preset</span>
              <select
                aria-label="Model preset"
                className="unit-select"
                value={presetId}
                onChange={(e) => handlePresetChange(e.target.value as ModelPresetId)}
              >
                {(Object.keys(MODEL_PRESETS) as ModelPresetId[]).map((id) => (
                  <option key={id} value={id}>
                    {MODEL_PRESETS[id].label}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" className="btn" onClick={undoModel} disabled={!past.length} title="Undo (Ctrl/Cmd+Z)">Undo</button>
            <button type="button" className="btn" onClick={redoModel} disabled={!future.length} title="Redo (Ctrl+Y / Cmd+Shift+Z)">Redo</button>
            <label className="unit-switcher">
              <span className="unit-label">Units</span>
              <select
                aria-label="Unit system"
                className="unit-select"
                value={unitSystem}
                onChange={(e) => setUnitSystem(e.target.value as DisplayUnitSystem)}
              >
                {UNIT_SYSTEM_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </label>

            <input
              ref={fileInputRef}
              type="file"
              accept=".s2k,.txt"
              className="hidden-input"
              onChange={handleImportS2k}
              aria-label="Import S2K file"
            />
            <button
              id="btn-import-s2k"
              type="button"
              className="btn"
              onClick={() => fileInputRef.current?.click()}
            >
              Import .s2k
            </button>
            <button
              id="btn-export-s2k"
              type="button"
              className="btn"
              onClick={() => void handleExportS2k()}
            >
              Export .s2k
            </button>
            <input
              ref={ifcInputRef}
              type="file"
              accept=".ifc"
              className="hidden-input"
              onChange={handleImportIfc}
              aria-label="Import IFC file"
            />
            <button
              id="btn-import-ifc"
              type="button"
              className="btn"
              onClick={() => ifcInputRef.current?.click()}
            >
              Import .ifc
            </button>
            <button
              id="btn-export-ifc"
              type="button"
              className="btn"
              onClick={() => void handleExportIfc()}
            >
              Export .ifc
            </button>
            <button
              id="btn-governance"
              type="button"
              className="btn"
              onClick={() => void openGovernanceModal()}
            >
              Versions
            </button>
            <button
              id="btn-export-report"
              type="button"
              className="btn"
              onClick={handleExportMarkdownReport}
            >
              Export Report (.md)
            </button>
            <button
              id="btn-print-report"
              type="button"
              className="btn"
              onClick={() => setReportOpen(true)}
            >
              Print Report
            </button>

            <div className="status-pill" title={`API endpoint: ${apiBaseUrl}`}>
              <span
                className={`status-dot ${
                  apiStatus === "online"
                    ? "status-dot--online"
                    : apiStatus === "offline"
                      ? "status-dot--offline"
                      : ""
                }`}
              />
              <span>
                {apiStatus === "online"
                  ? "Solver Online"
                  : apiStatus === "offline"
                    ? "Solver Offline"
                    : "Connecting..."}
              </span>
            </div>
          </div>
        </header>

        <div className="workspace-left">
          <section className="viewport-pane" aria-label="3D Structural Viewport">
            <div className="viewport-toolbar" role="toolbar" aria-label="Viewport visualization modes">
              <div className="viz-btn-group">
                <button
                  type="button"
                  aria-pressed={vizMode === "model"}
                  className={`viz-btn ${vizMode === "model" ? "is-active" : ""}`}
                  onClick={() => setVizMode("model")}
                >
                  Model
                </button>
                <button
                  type="button"
                  aria-pressed={vizMode === "deformed"}
                  className={`viz-btn ${vizMode === "deformed" ? "is-active" : ""}`}
                  disabled={!hasDeformedData}
                  title={hasDeformedData ? "Show deformed shape" : "Run static or P-Delta analysis first"}
                  onClick={() => {
                    if (!hasLinearDisp && hasPDeltaDisp) setDeformedSource("pdelta");
                    setVizMode("deformed");
                  }}
                >
                  Deformed Shape
                </button>
                <button
                  type="button"
                  aria-pressed={vizMode === "mode"}
                  className={`viz-btn ${vizMode === "mode" ? "is-active" : ""}`}
                  disabled={!hasModeData}
                  title={hasModeData ? "Animate vibration mode shape" : "Run modal analysis first"}
                  onClick={() => setVizMode("mode")}
                >
                  Mode Shape
                </button>
                <button
                  type="button"
                  aria-pressed={vizMode === "forces"}
                  className={`viz-btn ${vizMode === "forces" ? "is-active" : ""}`}
                  disabled={!hasForceData}
                  title={hasForceData ? "Show internal force diagrams" : "Run linear static analysis first"}
                  onClick={() => setVizMode("forces")}
                >
                  Force Diagrams
                </button>
                <button
                  type="button"
                  aria-pressed={vizMode === "shell-stress"}
                  className={`viz-btn ${vizMode === "shell-stress" ? "is-active" : ""}`}
                  disabled={!hasShellStress}
                  title={hasShellStress ? "Show shell stress contours" : "Run linear static analysis on a shell model first"}
                  onClick={() => setVizMode("shell-stress")}
                >
                  Shell Stress
                </button>
              </div>

              {resultOptions.length > 1 && (vizMode === "deformed" || vizMode === "forces" || vizMode === "shell-stress") && (
                <select
                  aria-label="Result case or combination"
                  className="toolbar-select"
                  value={activeResultKey}
                  onChange={(event) => setSelectedResultKey(event.target.value)}
                >
                  {resultOptions.map((option) => (
                    <option key={option.key} value={option.key}>{option.label}</option>
                  ))}
                </select>
              )}

              {vizMode === "forces" && (
                <select
                  aria-label="Force diagram type"
                  className="toolbar-select"
                  value={forceComponent}
                  onChange={(e) => setForceComponent(e.target.value as ForceComponent)}
                >
                  <option value="BMD">BMD (Moment)</option>
                  <option value="SFD">SFD (Shear)</option>
                  <option value="AFD">AFD (Axial)</option>
                </select>
              )}

              {vizMode === "shell-stress" && (
                <select
                  aria-label="Shell stress component"
                  className="toolbar-select"
                  value={shellStressComponent}
                  onChange={(event) => setShellStressComponent(event.target.value as ShellStressComponent)}
                >
                  <option value="von_mises_top">Top face von Mises</option>
                  <option value="von_mises_bottom">Bottom face von Mises</option>
                </select>
              )}

              {vizMode === "deformed" && hasLinearDisp && hasPDeltaDisp && (
                <select
                  aria-label="Deformed shape source"
                  className="toolbar-select"
                  value={deformedSource}
                  onChange={(e) => setDeformedSource(e.target.value as "linear" | "pdelta")}
                >
                  <option value="linear">Linear Static</option>
                  <option value="pdelta">P-Delta</option>
                </select>
              )}

              {vizMode === "mode" && modalResult && modalResult.frequencies.length > 0 && (
                <select
                  aria-label="Mode number"
                  className="toolbar-select"
                  value={selectedModeIdx}
                  onChange={(e) => setSelectedModeIdx(Number(e.target.value))}
                >
                  {modalResult.frequencies.map((f, idx) => (
                    <option key={idx} value={idx}>
                      Mode {idx + 1} ({f.toFixed(2)} Hz)
                    </option>
                  ))}
                </select>
              )}

              {(vizMode === "deformed" || vizMode === "mode") && (
                <label className="toolbar-check">
                  <span>Scale</span>
                  <input
                    type="range"
                    aria-label="Deformation scale"
                    min={0.1}
                    max={10}
                    step={0.1}
                    value={deformationScale}
                    onChange={(e) => setDeformationScale(Number(e.target.value))}
                    style={{ width: 68 }}
                  />
                </label>
              )}

              <label className="toolbar-check">
                <input
                  type="checkbox"
                  checked={showLoads}
                  onChange={(e) => setShowLoads(e.target.checked)}
                />
                <span>Show Loads</span>
              </label>

              {(vizMode === "deformed" || vizMode === "mode") && (
                <label className="toolbar-check">
                  <input
                    type="checkbox"
                    checked={animate}
                    onChange={(e) => setAnimate(e.target.checked)}
                  />
                  <span>Animate</span>
                </label>
              )}
            </div>

            <StructuralViewport
              model={model}
              selected={selected}
              designChecks={designChecksById}
              vizMode={vizMode}
              showLoads={showLoads}
              animate={animate}
              forceComponent={forceComponent}
              displacements={activeDisplacements}
              memberDisplacements={activeMemberDisplacements}
              modeShape={activeModeShape}
              memberModeShape={activeMemberModeShape}
              memberStations={activeStations}
              areaStresses={activeAreaStresses}
              areaStressComponent={shellStressComponent}
              showStressContours={vizMode === "shell-stress"}
              deformationScale={deformationScale}
              onSelect={setSelected}
            />

            {(selectedFrame || selectedArea) && (
              <div className="selected-member-hud" aria-label="Selected object details">
                <strong>{selectedFrame ? `Member ${selectedFrame.id}` : `Area ${selectedArea?.id}`}</strong>
                {selectedFrame && (
                  <>
                    <span>Section: {selectedSection?.designation ?? selectedSection?.id ?? selectedFrame.section_id}</span>
                    {designChecksById[selected] && (
                      <span>D/C: {designChecksById[selected].ratio.toFixed(3)} · {designChecksById[selected].status}</span>
                    )}
                    {selectedStation && (
                      <span>
                        |M| {formatQuantity(selectedMoment, "moment", unitSystem)} {UNIT_LABELS[unitSystem].moment}
                        {" · "}
                        |V| {formatQuantity(selectedShear, "force", unitSystem)} {UNIT_LABELS[unitSystem].force}
                      </span>
                    )}
                  </>
                )}
                {selectedAreaStress && (
                  <span>
                    Top face von Mises: {((selectedAreaStress.von_mises_top ?? selectedAreaStress.von_mises ?? 0) / 1e6).toFixed(2)} MPa
                  </span>
                )}
              </div>
            )}

            <div className="viewport-legend" aria-label="Viewport legend">
              <span className="legend-item">
                <span className="legend-swatch" style={{ background: "#38bdf8" }} />
                Frame
              </span>
              <span className="legend-item">
                <span className="legend-swatch" style={{ background: "#f59e0b" }} />
                Selected
              </span>
              <span className="legend-item">
                <span className="legend-swatch" style={{ background: "#34d399" }} />
                PASS
              </span>
              <span className="legend-item">
                <span className="legend-swatch" style={{ background: "#fb7185" }} />
                FAIL
              </span>
              {forceLegendMax && (
                <span className="legend-item legend-emphasis">{forceLegendMax}</span>
              )}
              {shellStressLegend && (
                <span className="legend-item legend-emphasis">{shellStressLegend}</span>
              )}
            </div>
          </section>

          <section className="bottom-dock" aria-label="Database Tables and Analysis Controls">
            <div className="dock-tabs" role="tablist">
              <button
                type="button"
                role="tab"
                aria-selected={dockTab === "tables"}
                className={`dock-tab ${dockTab === "tables" ? "is-active" : ""}`}
                onClick={() => setDockTab("tables")}
              >
                Database Tables
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={dockTab === "analysis"}
                className={`dock-tab ${dockTab === "analysis" ? "is-active" : ""}`}
                onClick={() => setDockTab("analysis")}
              >
                Analysis &amp; Design
              </button>
              {notice && (
                <span className="dock-notice" role="status">
                  {notice}
                </span>
              )}
            </div>

            {dockTab === "tables" ? (
              <DatabaseTables
                model={model}
                unitSystem={unitSystem}
                selectedMember={selected}
                designChecksById={designChecksById}
                steelChecks={designChecksList}
                concreteChecks={concreteChecks}
                onSelectMember={setSelected}
                onModelEdit={handleModelEdit}
              />
            ) : (
              <AnalysisPanel
                model={model}
                unitSystem={unitSystem}
                selectedMember={selected}
                staticResult={staticResult}
                modalResult={modalResult}
                spectrumResult={spectrumResult}
                pDeltaResult={pDeltaResult}
                pushoverResult={pushoverResult}
                timeHistoryResult={timeHistoryResult}
                frfResult={frfResult}
                psdResult={psdResult}
                sniSeismicResult={sniSeismicResult}
                steelChecks={designChecksList}
                concreteChecks={concreteChecks}
                onStaticResult={(res) => {
                  setStaticResult(res);
                  setNotice(null);
                  setAnalysisSummary((prev) => ({
                    max_displacement_m: res.max_displacement_m,
                    max_displacement_joint: res.max_displacement_joint,
                    fundamental_frequency_hz: prev?.fundamental_frequency_hz ?? modalResult?.frequencies[0] ?? 0,
                    fundamental_period_s: prev?.fundamental_period_s ?? modalResult?.periods[0] ?? 0,
                    member_forces: res.member_forces,
                    displacements: res.displacements,
                    reactions: res.reactions,
                    member_stations: res.member_stations,
                    load_case_id: res.load_case_id,
                  }));
                }}
                onModalResult={(res) => {
                  setModalResult(res);
                  setSelectedModeIdx(0);
                  setNotice(null);
                }}
                onSpectrumResult={setSpectrumResult}
                onPDeltaResult={setPDeltaResult}
                onPushoverResult={setPushoverResult}
                onTimeHistoryResult={setTimeHistoryResult}
                onFrfResult={setFrfResult}
                onPsdResult={setPsdResult}
                onSniSeismicResult={setSniSeismicResult}
                onSteelChecks={setDesignChecksList}
                onConcreteCheck={(chk) =>
                  setConcreteChecks((prev) => [
                    ...prev.filter((item) => item.member_id !== chk.member_id),
                    chk,
                  ])
                }
              />
            )}
          </section>
        </div>

        <aside className="sidebar-pane" aria-label="Model Inspector and AI Assistant">
          <section className="sidebar-section">
            <div className="section-header">
              <h2 className="section-title">Solver Summary</h2>
              <span className="selected-badge">Selected: {selected}</span>
            </div>

            <div className="metrics-row">
              <div className="metric-box">
                <span className="metric-label">Max Disp</span>
                <span className="metric-value">{formatDisp(displayMaxDisp, unitSystem)}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Mode 1 (f₁)</span>
                <span className="metric-value">{formatFreq(displayF1)}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Period (T₁)</span>
                <span className="metric-value">{formatPeriod(displayT1)}</span>
              </div>
            </div>
          </section>

          <section className="chat-scroll" aria-label="Engineering assistant messages">
            {chatHistory.map((entry, index) => (
              <div
                key={index}
                className={`chat-bubble ${
                  entry.role === "user"
                    ? "chat-bubble--user"
                    : entry.role === "error"
                      ? "chat-bubble--error"
                      : ""
                }`}
              >
                <span style={{ whiteSpace: "pre-wrap" }}>{entry.content}</span>
                {entry.meta && <span className="chat-meta">{entry.meta}</span>}
              </div>
            ))}
          </section>

          <footer className="composer-area">
            <div className="quick-prompts">
              {QUICK_PROMPTS.map((sample) => (
                <button
                  key={sample}
                  type="button"
                  className="chip-btn"
                  disabled={isLoading}
                  onClick={() => void submitPrompt(sample)}
                >
                  {sample.length > 34 ? `${sample.slice(0, 34)}…` : sample}
                </button>
              ))}
            </div>
            <form
              className="composer-form"
              onSubmit={(event) => {
                event.preventDefault();
                void submitPrompt(chat);
              }}
            >
              <input
                id="chat-input"
                aria-label="Engineering chat"
                className="composer-input"
                placeholder="Ask, create, modify, or analyze…"
                value={chat}
                onChange={(event) => setChat(event.target.value)}
              />
              <button id="btn-send-chat" type="submit" className="btn btn-primary" disabled={isLoading}>
                {isLoading ? "Running…" : "Send"}
              </button>
            </form>
          </footer>
        </aside>
      </main>

      {reportOpen && (
        <ReportView markdown={reportMarkdown} onClose={() => setReportOpen(false)} />
      )}
      {govOpen && (
        <div
          role="dialog"
          aria-label="Model Versions and RBAC Approvals"
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(2, 6, 23, 0.78)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            zIndex: 50,
            padding: "1rem",
          }}
        >
          <div style={{ background: "#0f172a", border: "1px solid #334155", borderRadius: 10, padding: "1.25rem", width: "min(680px, 96vw)", maxHeight: "84vh", overflowY: "auto", color: "#e2e8f0" }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "0.75rem" }}>
              <h2 style={{ margin: 0, fontSize: "1.05rem" }}>Immutable Versions &amp; RBAC Approvals</h2>
              <button type="button" className="btn" onClick={() => setGovOpen(false)}>Close</button>
            </div>
            <div style={{ display: "flex", gap: "0.5rem", marginBottom: "0.75rem", flexWrap: "wrap" }}>
              <input
                aria-label="Version change summary"
                value={commitSummary}
                onChange={(e) => setCommitSummary(e.target.value)}
                style={{ flex: 1, minWidth: 200, padding: "0.4rem 0.6rem", background: "#1e293b", border: "1px solid #334155", borderRadius: 6, color: "#f8fafc" }}
              />
              <button id="btn-commit-version" type="button" className="btn btn-primary" onClick={() => void handleCommitVersion()}>
                Commit Version
              </button>
              <button id="btn-approve-version" type="button" className="btn" onClick={() => void handleApproveLatest()}>
                Approve Latest
              </button>
            </div>
            {govStatus && (
              <div className="muted-note" role="status" style={{ marginBottom: "0.75rem", fontSize: "0.82rem", color: "#38bdf8" }}>
                {govStatus}
              </div>
            )}
            <h3 style={{ fontSize: "0.85rem", margin: "0.5rem 0" }}>Committed Versions ({versions.length})</h3>
            <table className="data-table" style={{ marginBottom: "0.75rem" }}>
              <thead><tr><th>Version</th><th>Hash</th><th>Author</th><th>Summary</th></tr></thead>
              <tbody>
                {versions.length ? versions.map((v) => (
                  <tr key={v.version_id}>
                    <td>{v.version_id.slice(0, 8)}…</td>
                    <td>{v.model_hash.slice(0, 12)}…</td>
                    <td>{v.author} ({v.role})</td>
                    <td>{v.change_summary}</td>
                  </tr>
                )) : <tr><td colSpan={4} className="empty-cell">No committed versions yet.</td></tr>}
              </tbody>
            </table>
            <h3 style={{ fontSize: "0.85rem", margin: "0.5rem 0" }}>Approvals ({approvals.length})</h3>
            <table className="data-table">
              <thead><tr><th>Decision</th><th>Reviewer</th><th>Auth</th><th>Codes</th></tr></thead>
              <tbody>
                {approvals.length ? approvals.map((a) => (
                  <tr key={a.approval_id}>
                    <td>{a.decision}</td>
                    <td>{a.reviewer_id} ({a.reviewer_role})</td>
                    <td>{a.professional_auth}</td>
                    <td style={{ whiteSpace: "normal", wordBreak: "break-word" }}>{a.code_editions.join(", ")}</td>
                  </tr>
                )) : <tr><td colSpan={4} className="empty-cell">No approvals recorded yet.</td></tr>}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </>
  );
}

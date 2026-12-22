"use client";

import dynamic from "next/dynamic";
import { type ChangeEvent, useEffect, useMemo, useRef, useState } from "react";

import {
  type AnalysisSummary,
  checkHealth,
  type DesignCheck,
  exportS2k,
  getApiBaseUrl,
  importS2k,
  runAgentPrompt,
  type StructuralModelPayload,
} from "../lib/api";

const StructuralViewport = dynamic(() => import("./StructuralViewport"), { ssr: false });

interface ChatEntry {
  role: "user" | "assistant" | "error";
  content: string;
  meta?: string;
}

const DEFAULT_MEMBERS = [
  { id: "C1", section: "W12X40" },
  { id: "C2", section: "W12X40" },
  { id: "B1", section: "W12X40" },
];

const QUICK_PROMPTS = [
  "Create a 6 m by 3.5 m steel portal frame, analyze it, and run steel design",
  "Check AISC steel design and optimize failing sections",
  "What are the member forces?",
];

function formatDisp(value: number | undefined): string {
  if (value === undefined) return "--";
  return `${(value * 1000).toFixed(2)} mm`;
}

function formatFreq(value: number | undefined): string {
  if (value === undefined || value <= 0) return "--";
  return `${value.toFixed(2)} Hz`;
}

function formatPeriod(value: number | undefined): string {
  if (value === undefined || value <= 0) return "--";
  return `${value.toFixed(3)} s`;
}

export default function HomePage() {
  const [model, setModel] = useState<StructuralModelPayload | null>(null);
  const [analysisSummary, setAnalysisSummary] = useState<AnalysisSummary | null>(null);
  const [designChecksList, setDesignChecksList] = useState<DesignCheck[]>([]);
  const [selected, setSelected] = useState("B1");
  const [chat, setChat] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [apiStatus, setApiStatus] = useState<"checking" | "online" | "offline">("checking");
  const [lastProvider, setLastProvider] = useState<string>("deterministic");
  const [lastCitations, setLastCitations] = useState<string[]>([]);
  const [chatHistory, setChatHistory] = useState<ChatEntry[]>([
    {
      role: "assistant",
      content:
        "Connected studio ready. Describe a frame to generate, analyze with the 6-DOF FEA solver, check AISC 360 steel ratios, and export .s2k.",
    },
  ]);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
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

  const designChecksById = useMemo(() => {
    const map: Record<string, DesignCheck> = {};
    for (const check of designChecksList) {
      map[check.member_id] = check;
    }
    return map;
  }, [designChecksList]);

  const tableRows = useMemo(() => {
    if (!model) {
      return DEFAULT_MEMBERS.map((item) => ({
        id: item.id,
        section: item.section,
        check: designChecksById[item.id],
      }));
    }
    const sectionMap = new Map(
      model.frame_sections.map((sec) => [sec.id, sec.designation ?? sec.id]),
    );
    return model.frames.map((frame) => ({
      id: frame.id,
      section: sectionMap.get(frame.section_id) ?? frame.section_id,
      check: designChecksById[frame.id],
    }));
  }, [model, designChecksById]);

  async function submitPrompt(promptText: string) {
    const trimmed = promptText.trim();
    if (!trimmed || isLoading) return;

    setChat("");
    setIsLoading(true);
    setChatHistory((history) => [...history, { role: "user", content: trimmed }]);

    try {
      const response = await runAgentPrompt({
        prompt: trimmed,
        model,
        selectedMemberId: selected,
      });

      if (response.model) {
        setModel(response.model);
        if (!response.model.frames.some((frame) => frame.id === selected) && response.model.frames[0]) {
          setSelected(response.model.frames[0].id);
        }
      }
      if (response.analysis_summary) {
        setAnalysisSummary(response.analysis_summary);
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
    if (!model) return;
    try {
      const { text } = await exportS2k(model, "SI");
      const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "sap-cloud-model.s2k";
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
      setModel(imported);
      setAnalysisSummary(null);
      setDesignChecksList([]);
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

  function exportReport() {
    const report = JSON.stringify(
      {
        selectedMember: selected,
        provider: lastProvider,
        citations: lastCitations,
        status: analysisSummary ? "Verified 6-DOF solver output" : "No analysis run yet",
        model,
        analysisSummary,
        designChecks: designChecksList,
      },
      null,
      2,
    );
    const url = URL.createObjectURL(new Blob([report], { type: "application/json" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "sap-cloud-calculation-report.json";
    anchor.click();
    URL.revokeObjectURL(url);
  }

  return (
    <main className="studio-shell">
      <section className="viewport-pane" aria-label="3D Structural Viewport">
        <header className="viewport-overlay">
          <div className="brand-card">
            <h1 className="brand-title">SAP Cloud</h1>
            <span className="brand-subtitle">Structural Analysis &amp; AI Design Studio</span>
          </div>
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
        </header>

        <StructuralViewport
          model={model}
          selected={selected}
          designChecks={designChecksById}
          onSelect={setSelected}
        />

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
        </div>
      </section>

      <aside className="sidebar-pane" aria-label="Model Inspector and AI Assistant">
        <section className="sidebar-section">
          <div className="section-header">
            <h2 className="section-title">Analysis &amp; Members</h2>
            <span className="selected-badge">Selected: {selected}</span>
          </div>

          <div className="metrics-row">
            <div className="metric-box">
              <span className="metric-label">Max Disp</span>
              <span className="metric-value">{formatDisp(analysisSummary?.max_displacement_m)}</span>
            </div>
            <div className="metric-box">
              <span className="metric-label">Mode 1 (f₁)</span>
              <span className="metric-value">{formatFreq(analysisSummary?.fundamental_frequency_hz)}</span>
            </div>
            <div className="metric-box">
              <span className="metric-label">Period (T₁)</span>
              <span className="metric-value">{formatPeriod(analysisSummary?.fundamental_period_s)}</span>
            </div>
          </div>

          <div className="table-wrap">
            <table className="member-table" id="member-table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Section</th>
                  <th>D/C</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {tableRows.map(({ id, section, check }) => (
                  <tr
                    key={id}
                    onClick={() => setSelected(id)}
                    className={selected === id ? "is-selected" : undefined}
                  >
                    <td>{id}</td>
                    <td>{section}</td>
                    <td>{check ? check.ratio.toFixed(2) : "--"}</td>
                    <td>
                      {check ? (
                        <span
                          className={`status-chip ${
                            check.status === "PASS" ? "status-chip--pass" : "status-chip--fail"
                          }`}
                        >
                          {check.status}
                        </span>
                      ) : (
                        <span className="status-chip status-chip--pending">--</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="sidebar-section">
          <div className="action-bar">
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
              disabled={!model}
              onClick={handleExportS2k}
            >
              Export .s2k
            </button>
            <button
              id="btn-export-report"
              type="button"
              className="btn"
              onClick={exportReport}
            >
              Export JSON report
            </button>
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
              <span>{entry.content}</span>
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
                onClick={() => submitPrompt(sample)}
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
              placeholder="Generate, analyze, or check design…"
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
  );
}

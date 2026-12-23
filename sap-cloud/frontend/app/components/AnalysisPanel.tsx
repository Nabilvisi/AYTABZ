"use client";

import { useMemo, useState } from "react";

import {
  type ConcreteCheck,
  type DesignCheck,
  envelopeDemandsFromStations,
  type LinearStaticResult,
  type ModalResult,
  type PDeltaResult,
  type PSDResult,
  type PushoverResult,
  runConcreteDesign,
  runLinearStatic,
  runModalAnalysis,
  runPDelta,
  runPsdAnalysis,
  runPushover,
  runSniConcreteBeam,
  runSniSeismic,
  runSniSeismicSteel,
  runSpectrumAnalysis,
  runSteadyStateFrf,
  runSteelCheck,
  runTimeHistory,
  type SniDesignTrace,
  type SniSeismicResult,
  type SpectrumParameters,
  type SpectrumResult,
  type SteadyStateResult,
  type StructuralModelPayload,
  type TimeHistoryResult,
} from "../../lib/api";
import {
  type DisplayUnitSystem,
  formatDisp,
  formatNumber,
  formatQuantity,
  formatRebarArea,
  toSiInput,
  UNIT_LABELS,
} from "../../lib/units";

type AnalysisSubTab = "static-modal" | "spectrum" | "time-history" | "frf-psd" | "p-delta" | "pushover" | "design" | "sni";

interface AnalysisPanelProps {
  model: StructuralModelPayload;
  unitSystem: DisplayUnitSystem;
  selectedMember: string;
  staticResult: LinearStaticResult | null;
  modalResult: ModalResult | null;
  spectrumResult: SpectrumResult | null;
  pDeltaResult: PDeltaResult | null;
  pushoverResult: PushoverResult | null;
  timeHistoryResult?: TimeHistoryResult | null;
  frfResult?: SteadyStateResult | null;
  psdResult?: PSDResult | null;
  sniSeismicResult?: SniSeismicResult | null;
  steelChecks: DesignCheck[];
  concreteChecks: ConcreteCheck[];
  onStaticResult: (res: LinearStaticResult) => void;
  onModalResult: (res: ModalResult) => void;
  onSpectrumResult: (res: SpectrumResult) => void;
  onPDeltaResult: (res: PDeltaResult) => void;
  onPushoverResult: (res: PushoverResult) => void;
  onTimeHistoryResult?: (res: TimeHistoryResult) => void;
  onFrfResult?: (res: SteadyStateResult) => void;
  onPsdResult?: (res: PSDResult) => void;
  onSniSeismicResult?: (res: SniSeismicResult) => void;
  onSteelChecks: (checks: DesignCheck[]) => void;
  onConcreteCheck: (check: ConcreteCheck) => void;
}

function spectrumSaClient(T: number, p: SpectrumParameters): number {
  if (p.sds <= 0) return 0;
  const ts = p.sd1 > 0 ? p.sd1 / p.sds : 0;
  const t0 = 0.2 * ts;
  if (T < t0 && t0 > 0) return p.sds * (0.4 + 0.6 * (T / t0));
  if (T <= ts) return p.sds;
  if (T <= p.tl) return T > 0 ? p.sd1 / T : p.sds;
  return T > 0 ? (p.sd1 * p.tl) / (T * T) : p.sds;
}

export default function AnalysisPanel(props: AnalysisPanelProps) {
  const { model, unitSystem } = props;
  const u = UNIT_LABELS[unitSystem];

  const [tab, setTab] = useState<AnalysisSubTab>("static-modal");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<Record<string, boolean>>({});
  const [steelNote, setSteelNote] = useState<string | null>(null);
  const [driftLimit, setDriftLimit] = useState("0.020");

  // Spectrum params
  const [sds, setSds] = useState("0.8");
  const [sd1, setSd1] = useState("0.4");
  const [tl, setTl] = useState("8");
  const [rFactor, setRFactor] = useState("8");
  const [ieFactor, setIeFactor] = useState("1");
  const [combinationMethod, setCombinationMethod] = useState<"SRSS" | "CQC">("SRSS");
  const [dampingRatio, setDampingRatio] = useState("0.05");

  // P-Delta params
  const [loadFactor, setLoadFactor] = useState("1.0");

  // Pushover params
  const [pushSteps, setPushSteps] = useState("20");

  // Time history & FRF/PSD params
  const [thMethod, setThMethod] = useState<"newmark" | "hht">("newmark");
  const [thDt, setThDt] = useState("0.01");
  const [thDuration, setThDuration] = useState("2.0");
  const [thDamping, setThDamping] = useState("0.05");
  const [thAlphaOs, setThAlphaOs] = useState("0.9");
  const [frfMinHz, setFrfMinHz] = useState("0.5");
  const [frfMaxHz, setFrfMaxHz] = useState("15");
  const [frfDamping, setFrfDamping] = useState("0.05");
  const [psdInputVal, setPsdInputVal] = useState("1000");

  // SNI 1726:2019 5-story default parameters (matches §15.3 benchmark)
  const [sniStories, setSniStories] = useState("5");
  const [sniStoryWeight, setSniStoryWeight] = useState("4000");
  const [sniStoryHeight, setSniStoryHeight] = useState("4.0");
  const [sniSds, setSniSds] = useState("0.90");
  const [sniSd1, setSniSd1] = useState("0.50");
  const [sniR, setSniR] = useState("8.0");
  const [sniConcreteTrace, setSniConcreteTrace] = useState<SniDesignTrace | null>(null);
  const [sniSteelTrace, setSniSteelTrace] = useState<SniDesignTrace | null>(null);

  // Concrete design params
  const defaultRect = useMemo(() => {
    const f = model.frames.find((fr) => fr.id === props.selectedMember) ?? model.frames[0];
    const sec = f ? model.frame_sections.find((s) => s.id === f.section_id) : undefined;
    if (sec && sec.kind === "rectangular") {
      return { width: sec.width ?? 0.3, height: sec.height ?? 0.5 };
    }
    return { width: 0.3, height: 0.5 };
  }, [model, props.selectedMember]);

  const [rcMember, setRcMember] = useState<string>(props.selectedMember || model.frames[0]?.id || "");
  const [rcWidth, setRcWidth] = useState<string>(() =>
    formatQuantity(defaultRect.width, "length", unitSystem),
  );
  const [rcHeight, setRcHeight] = useState<string>(() =>
    formatQuantity(defaultRect.height, "length", unitSystem),
  );
  const [rcFc, setRcFc] = useState("28");
  const [rcFy, setRcFy] = useState("420");

  async function withRun(key: string, fn: () => Promise<void>) {
    setError(null);
    setLoading((prev) => ({ ...prev, [key]: true }));
    try {
      await fn();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Analysis request failed.");
    } finally {
      setLoading((prev) => ({ ...prev, [key]: false }));
    }
  }

  async function handleRunStaticModal() {
    await withRun("staticModal", async () => {
      const [sRes, mRes] = await Promise.all([
        runLinearStatic(model),
        runModalAnalysis(model, 6),
      ]);
      props.onStaticResult(sRes);
      props.onModalResult(mRes);
    });
  }

  async function handleRunSpectrum() {
    await withRun("spectrum", async () => {
      const params: SpectrumParameters = {
        sds: Number(sds) || 0,
        sd1: Number(sd1) || 0,
        tl: Number(tl) || 8,
        r: Math.max(0.1, Number(rFactor) || 1),
        ie: Number(ieFactor) || 1,
        combination_method: combinationMethod,
        damping_ratio: Number(dampingRatio) || 0.05,
      };
      const res = await runSpectrumAnalysis(model, { parameters: params });
      props.onSpectrumResult(res);
    });
  }

  async function handleRunPDelta() {
    await withRun("pdelta", async () => {
      const lf = Number(loadFactor);
      const res = await runPDelta(model, Number.isFinite(lf) ? lf : 1.0);
      props.onPDeltaResult(res);
    });
  }

  async function handleRunPushover() {
    await withRun("pushover", async () => {
      const st = Math.max(2, Math.min(100, Math.round(Number(pushSteps) || 20)));
      const res = await runPushover(model, st);
      props.onPushoverResult(res);
    });
  }

  async function handleRunTimeHistory() {
    await withRun("timeHistory", async () => {
      const res = await runTimeHistory(model, {
        dt: Number(thDt) || 0.01,
        duration_s: Number(thDuration) || 2.0,
        damping_ratio: Number(thDamping) || 0.05,
        method: thMethod,
        alpha_os: Number(thAlphaOs) || 0.9,
      });
      props.onTimeHistoryResult?.(res);
    });
  }

  async function handleRunFrfPsd() {
    await withRun("frfPsd", async () => {
      const fmin = Number(frfMinHz) || 0.5;
      const fmax = Number(frfMaxHz) || 15.0;
      const xi = Number(frfDamping) || 0.05;
      const [frfRes, psdRes] = await Promise.all([
        runSteadyStateFrf(model, { freq_min_hz: fmin, freq_max_hz: fmax, n_points: 80, damping_ratio: xi }),
        runPsdAnalysis(model, { freq_min_hz: fmin, freq_max_hz: fmax, n_points: 80, input_psd_value: Number(psdInputVal) || 1000, damping_ratio: xi }),
      ]);
      props.onFrfResult?.(frfRes);
      props.onPsdResult?.(psdRes);
    });
  }

  async function handleRunSniSeismic() {
    await withRun("sniSeismic", async () => {
      const n = Math.max(1, Math.min(30, Math.round(Number(sniStories) || 5)));
      const w = Number(sniStoryWeight) || 4000;
      const h = Number(sniStoryHeight) || 4.0;
      const res = await runSniSeismic({
        story_weights_kn: Array(n).fill(w),
        story_heights_m: Array(n).fill(h),
        sds: Number(sniSds) || 0.9,
        sd1: Number(sniSd1) || 0.5,
        r_factor: Number(sniR) || 8.0,
        ie_factor: 1.0,
      });
      props.onSniSeismicResult?.(res);
    });
  }

  async function handleRunSniConcreteAndSteel() {
    await withRun("sniExtra", async () => {
      const [cRes, sRes] = await Promise.all([
        runSniConcreteBeam({
          member_id: props.selectedMember || "B1",
          width_m: 0.35,
          depth_m: 0.60,
          factored_moment_knm: 180.0,
          factored_shear_kn: 110.0,
          fc_mpa: 28.0,
          fy_mpa: 420.0,
        }),
        runSniSeismicSteel({
          member_id: props.selectedMember || "C1",
          designation: "W14X68",
          ductility_class: "SMF",
          fy_mpa: 345.0,
          sum_mpc_knm: 1400.0,
          sum_mpb_knm: 1000.0,
        }),
      ]);
      setSniConcreteTrace(cRes);
      setSniSteelTrace(sRes);
    });
  }

  async function handleRunSteel() {
    await withRun("steel", async () => {
      setSteelNote(null);
      let sRes = props.staticResult;
      if (!sRes) {
        sRes = await runLinearStatic(model);
        props.onStaticResult(sRes);
      }
      const env = envelopeDemandsFromStations(sRes.member_stations);
      const secMap = new Map(model.frame_sections.map((s) => [s.id, s]));
      const checks: DesignCheck[] = [];
      const skipped: string[] = [];
      for (const frame of model.frames) {
        const sec = secMap.get(frame.section_id);
        if (!sec || sec.kind !== "w_shape" || !sec.designation) {
          skipped.push(frame.id);
          continue;
        }
        const d = env[frame.id] ?? { axial: 0, moment: 0, shear: 0 };
        const res = await runSteelCheck({
          member_id: frame.id,
          axial_demand: d.axial,
          moment_demand: d.moment,
          designation: sec.designation,
          fy_mpa: 345,
        });
        checks.push(res);
      }
      props.onSteelChecks(checks);
      if (skipped.length) {
        setSteelNote(`Skipped non-W-shape members: ${skipped.join(", ")}`);
      }
    });
  }

  async function handleRunConcrete() {
    await withRun("concrete", async () => {
      const fid = rcMember && model.frames.some((f) => f.id === rcMember)
        ? rcMember
        : model.frames[0]?.id;
      if (!fid) throw new Error("No frame member available for concrete design.");

      let sRes = props.staticResult;
      if (!sRes) {
        sRes = await runLinearStatic(model);
        props.onStaticResult(sRes);
      }
      const env = envelopeDemandsFromStations(sRes.member_stations);
      const d = env[fid] ?? { axial: 0, moment: 0, shear: 0 };
      const bSi = toSiInput(rcWidth, "length", unitSystem) ?? 0.3;
      const hSi = toSiInput(rcHeight, "length", unitSystem) ?? 0.5;
      const fcVal = Number(rcFc) || 28;
      const fyVal = Number(rcFy) || 420;
      const res = await runConcreteDesign({
        member_id: fid,
        width: bSi,
        depth: hSi,
        factored_moment: d.moment,
        factored_shear: d.shear,
        fc_mpa: fcVal,
        fy_mpa: fyVal,
      });
      props.onConcreteCheck(res);
    });
  }

  const spectrumSvg = useMemo(() => {
    const p: SpectrumParameters = {
      sds: Number(sds) || 0,
      sd1: Number(sd1) || 0,
      tl: Number(tl) || 8,
      r: Math.max(0.1, Number(rFactor) || 1),
      ie: Number(ieFactor) || 1,
    };
    const w = 280;
    const h = 110;
    const pad = 22;
    const maxT = 4.0;
    const samples: [number, number][] = [];
    let maxSa = Math.max(p.sds, 0.2);
    for (let i = 0; i <= 80; i += 1) {
      const t = (i / 80) * maxT;
      const sa = spectrumSaClient(t, p) * (p.ie / p.r);
      if (sa > maxSa) maxSa = sa;
      samples.push([t, sa]);
    }
    const sx = (t: number) => pad + (t / maxT) * (w - 2 * pad);
    const sy = (sa: number) => h - pad - (sa / (maxSa * 1.1)) * (h - 2 * pad);
    const path = samples
      .map(([t, sa], idx) => `${idx === 0 ? "M" : "L"}${sx(t).toFixed(1)},${sy(sa).toFixed(1)}`)
      .join(" ");
    const periods = props.spectrumResult?.periods ?? props.modalResult?.periods ?? [];
    return { w, h, pad, maxT, path, sx, sy, periods, params: p };
  }, [sds, sd1, tl, rFactor, ieFactor, props.spectrumResult, props.modalResult]);

  const pushoverSvg = useMemo(() => {
    const po = props.pushoverResult;
    if (!po || !po.roof_displacements.length) return null;
    const zs = model.joints.map((j) => j.position[2]);
    const H = Math.max(0.1, Math.max(...zs) - Math.min(...zs));
    const pts = po.roof_displacements.map((d, i) => ({
      drift: (d / H) * 100,
      v: po.base_shears[i] ?? 0,
    }));
    const w = 280;
    const h = 115;
    const pad = 24;
    const maxD = Math.max(...pts.map((p) => p.drift), 0.1);
    const maxV = Math.max(...pts.map((p) => p.v), 1000);
    const sx = (x: number) => pad + (x / maxD) * (w - 2 * pad);
    const sy = (y: number) => h - pad - (y / (maxV * 1.1)) * (h - 2 * pad);
    const path = pts
      .map((p, i) => `${i === 0 ? "M" : "L"}${sx(p.drift).toFixed(1)},${sy(p.v).toFixed(1)}`)
      .join(" ");
    return { w, h, pad, path, pts, H };
  }, [props.pushoverResult, model]);

  const thSvg = useMemo(() => {
    const th = props.timeHistoryResult;
    if (!th || !th.times.length) return null;
    const w = 280;
    const h = 110;
    const pad = 20;
    const maxT = Math.max(th.times[th.times.length - 1] ?? 1, 1e-6);
    const maxU = Math.max(...th.displacement_history.map((x) => Math.abs(x)), 1e-9);
    const sx = (t: number) => pad + (t / maxT) * (w - 2 * pad);
    const sy = (val: number) => h / 2 - (val / (maxU * 1.15)) * ((h - 2 * pad) / 2);
    const path = th.displacement_history
      .map((val, i) => `${i === 0 ? "M" : "L"}${sx(th.times[i] ?? 0).toFixed(1)},${sy(val).toFixed(1)}`)
      .join(" ");
    return { w, h, pad, path };
  }, [props.timeHistoryResult]);

  const frfSvg = useMemo(() => {
    const frf = props.frfResult;
    if (!frf || !frf.frequencies_hz.length) return null;
    const w = 280;
    const h = 110;
    const pad = 20;
    const minF = frf.frequencies_hz[0] ?? 0;
    const maxF = Math.max(frf.frequencies_hz[frf.frequencies_hz.length - 1] ?? 1, minF + 1e-6);
    const maxM = Math.max(...frf.magnitudes, 1e-12);
    const sx = (f: number) => pad + ((f - minF) / (maxF - minF)) * (w - 2 * pad);
    const sy = (m: number) => h - pad - (m / (maxM * 1.1)) * (h - 2 * pad);
    const path = frf.magnitudes
      .map((m, i) => `${i === 0 ? "M" : "L"}${sx(frf.frequencies_hz[i] ?? 0).toFixed(1)},${sy(m).toFixed(1)}`)
      .join(" ");
    return { w, h, pad, path };
  }, [props.frfResult]);

  const staticEnv = useMemo(
    () => (props.staticResult ? envelopeDemandsFromStations(props.staticResult.member_stations) : null),
    [props.staticResult],
  );

  const modelHeight = useMemo(() => {
    const zs = model.joints.map((j) => j.position[2]);
    if (!zs.length) return 1;
    const h = Math.max(...zs) - Math.min(...zs);
    return h > 1e-6 ? h : 1;
  }, [model]);

  return (
    <div className="panel-body">
      <div className="subtabs" role="tablist" aria-label="Analysis and Design tabs">
        {([
          ["static-modal", "Static & Modal"],
          ["spectrum", "Response Spectrum"],
          ["time-history", "Time History"],
          ["frf-psd", "FRF / PSD"],
          ["p-delta", "P-Delta"],
          ["pushover", "Pushover"],
          ["design", "Design"],
          ["sni", "SNI Codes"],
        ] as [AnalysisSubTab, string][]).map(([id, label]) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={tab === id}
            className={`subtab-btn ${tab === id ? "is-active" : ""}`}
            onClick={() => setTab(id)}
          >
            {label}
          </button>
        ))}
      </div>

      {error && (
        <div role="alert" className="alert-banner">
          {error}
        </div>
      )}

      {tab === "static-modal" && (
        <div className="tab-content">
          <div className="inline-controls">
            <button
              id="btn-run-static-modal"
              type="button"
              className="btn btn-primary"
              disabled={Boolean(loading.staticModal)}
              onClick={() => void handleRunStaticModal()}
            >
              {loading.staticModal ? "Running..." : "Run Static & Modal"}
            </button>
            {props.staticResult && (
              <span className="muted-note">
                Case: {props.staticResult.load_case_id ?? "Default"} · Max disp:{" "}
                {formatDisp(props.staticResult.max_displacement_m, unitSystem)} at{" "}
                {props.staticResult.max_displacement_joint ?? "--"}
              </span>
            )}
          </div>
          {props.staticResult && (
            <div className="muted-note" data-testid="solver-provenance" style={{ fontSize: "0.75rem", marginBottom: "0.5rem" }}>
              <strong>Provenance:</strong>{" "}
              {props.staticResult.solver_version ?? "direct-stiffness-sparse-v1"} ·{" "}
              units: {props.staticResult.units ?? "SI"} ·{" "}
              {props.staticResult.model_hash ? `hash: ${props.staticResult.model_hash.slice(0, 12)}… · ` : ""}
              {props.staticResult.equilibrium_residual !== undefined
                ? `residual: ${props.staticResult.equilibrium_residual.toExponential(2)} · `
                : ""}
              {props.staticResult.timestamp_utc ?? ""}
            </div>
          )}
          {props.staticResult && model.joints.some((j) => j.restraint_id) && (
            <div className="compact-table-wrap" style={{ marginBottom: "0.5rem" }}>
              <table className="data-table" aria-label="Support reactions">
                <thead>
                  <tr>
                    <th>Support</th>
                    <th>FX ({u.force})</th>
                    <th>FY ({u.force})</th>
                    <th>FZ ({u.force})</th>
                    <th>MX ({u.moment})</th>
                    <th>MY ({u.moment})</th>
                    <th>MZ ({u.moment})</th>
                  </tr>
                </thead>
                <tbody>
                  {model.joints
                    .filter((j) => j.restraint_id)
                    .map((j) => {
                      const rv = props.staticResult!.reactions[j.id] ?? [0, 0, 0, 0, 0, 0];
                      return (
                        <tr key={j.id}>
                          <td>{j.id}</td>
                          <td>{formatQuantity(rv[0], "force", unitSystem)}</td>
                          <td>{formatQuantity(rv[1], "force", unitSystem)}</td>
                          <td>{formatQuantity(rv[2], "force", unitSystem)}</td>
                          <td>{formatQuantity(rv[3], "moment", unitSystem)}</td>
                          <td>{formatQuantity(rv[4], "moment", unitSystem)}</td>
                          <td>{formatQuantity(rv[5], "moment", unitSystem)}</td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
            </div>
          )}
          {props.staticResult?.story_drifts && props.staticResult.story_drifts.length > 0 && (
            <div className="compact-table-wrap">
              <label className="field"><span>Drift limit</span><input aria-label="Interstory drift limit" value={driftLimit} onChange={(e) => setDriftLimit(e.target.value)} /></label>
              <table className="data-table">
                <thead><tr><th>Story</th><th>Height (m)</th><th>Drift ratio</th><th>Limit</th><th>Status</th></tr></thead>
                <tbody>
                  {props.staticResult.story_drifts.map((row) => {
                    const limit = Number(driftLimit) || row.limit;
                    const status = row.drift_ratio <= limit ? "PASS" : "FAIL";
                    return <tr key={row.story}><td>{row.story}</td><td>{row.height_m.toFixed(3)}</td><td>{row.drift_ratio.toFixed(5)}</td><td>{limit.toFixed(3)}</td><td>{status}</td></tr>;
                  })}
                </tbody>
              </table>
            </div>
          )}

          <div className="split-tables">
            <div className="compact-table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Frame</th>
                    <th>P ({u.force})</th>
                    <th>V3 ({u.force})</th>
                    <th>M2 ({u.moment})</th>
                    <th>Env |M| ({u.moment})</th>
                  </tr>
                </thead>
                <tbody>
                  {props.staticResult && staticEnv ? (
                    model.frames.map((f) => {
                      const fv = props.staticResult!.member_forces[f.id] ?? [0, 0, 0, 0, 0, 0];
                      const env = staticEnv[f.id] ?? { axial: 0, moment: 0, shear: 0 };
                      return (
                        <tr key={f.id}>
                          <td>{f.id}</td>
                          <td>{formatQuantity(fv[0], "force", unitSystem)}</td>
                          <td>{formatQuantity(fv[2], "force", unitSystem)}</td>
                          <td>{formatQuantity(fv[4], "moment", unitSystem)}</td>
                          <td>{formatQuantity(env.moment, "moment", unitSystem)}</td>
                        </tr>
                      );
                    })
                  ) : (
                    <tr>
                      <td colSpan={5} className="empty-cell">
                        Run analysis to view verified member forces.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            <div className="compact-table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Mode</th>
                    <th>T (s)</th>
                    <th>f (Hz)</th>
                    <th>Mass X (%)</th>
                  </tr>
                </thead>
                <tbody>
                  {props.modalResult && props.modalResult.frequencies.length > 0 ? (
                    props.modalResult.frequencies.map((freq, idx) => (
                      <tr key={idx}>
                        <td>{idx + 1}</td>
                        <td>{(props.modalResult!.periods[idx] ?? 0).toFixed(3)}</td>
                        <td>{freq.toFixed(2)}</td>
                        <td>{(props.modalResult!.participation_ratios[idx] ?? 0).toFixed(1)}</td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={4} className="empty-cell">
                        No modal results yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {tab === "spectrum" && (
        <div className="tab-content spectrum-layout">
          <div className="param-grid">
            <label className="field">
              <span>SDS (g)</span>
              <input aria-label="SDS" value={sds} onChange={(e) => setSds(e.target.value)} />
            </label>
            <label className="field">
              <span>SD1 (g)</span>
              <input aria-label="SD1" value={sd1} onChange={(e) => setSd1(e.target.value)} />
            </label>
            <label className="field">
              <span>TL (s)</span>
              <input aria-label="TL" value={tl} onChange={(e) => setTl(e.target.value)} />
            </label>
            <label className="field">
              <span>R</span>
              <input aria-label="R factor" value={rFactor} onChange={(e) => setRFactor(e.target.value)} />
            </label>
            <label className="field">
              <span>Ie</span>
              <input aria-label="Ie factor" value={ieFactor} onChange={(e) => setIeFactor(e.target.value)} />
            </label>
            <label className="field">
              <span>Combination</span>
              <select aria-label="Spectrum combination method" value={combinationMethod} onChange={(e) => setCombinationMethod(e.target.value as "SRSS" | "CQC")}>
                <option value="SRSS">SRSS</option>
                <option value="CQC">CQC</option>
              </select>
            </label>
            <label className="field">
              <span>Damping ξ</span>
              <input aria-label="Damping ratio" value={dampingRatio} onChange={(e) => setDampingRatio(e.target.value)} />
            </label>
            <button
              id="btn-run-spectrum"
              type="button"
              className="btn btn-primary"
              disabled={Boolean(loading.spectrum)}
              onClick={() => void handleRunSpectrum()}
            >
              {loading.spectrum ? "Running..." : "Run Spectrum"}
            </button>
          </div>

          <div className="chart-box">
            <span className="chart-title">Design Spectrum Sa(T)·Ie/R (ASCE 7-16 / SNI 1726:2019 shape)</span>
            <svg width={spectrumSvg.w} height={spectrumSvg.h} viewBox={`0 0 ${spectrumSvg.w} ${spectrumSvg.h}`}>
              <line
                x1={spectrumSvg.pad}
                y1={spectrumSvg.h - spectrumSvg.pad}
                x2={spectrumSvg.w - spectrumSvg.pad}
                y2={spectrumSvg.h - spectrumSvg.pad}
                stroke="#475569"
              />
              <line
                x1={spectrumSvg.pad}
                y1={spectrumSvg.pad}
                x2={spectrumSvg.pad}
                y2={spectrumSvg.h - spectrumSvg.pad}
                stroke="#475569"
              />
              <path d={spectrumSvg.path} fill="none" stroke="#38bdf8" strokeWidth={2} />
              {spectrumSvg.periods.slice(0, 6).map((t, idx) => {
                if (t > spectrumSvg.maxT) return null;
                const sa = spectrumSaClient(t, spectrumSvg.params) * (spectrumSvg.params.ie / spectrumSvg.params.r);
                return (
                  <circle
                    key={idx}
                    cx={spectrumSvg.sx(t)}
                    cy={spectrumSvg.sy(sa)}
                    r={3.5}
                    fill="#f59e0b"
                  />
                );
              })}
            </svg>
          </div>

          <div className="compact-table-wrap">
            {props.spectrumResult && (
              <div className="result-summary">
                SRSS Base Shear:{" "}
                <strong>
                  {formatQuantity(props.spectrumResult.srss_base_shear, "force", unitSystem)} {u.force}
                </strong>
              </div>
            )}
            <table className="data-table">
              <thead>
                <tr>
                  <th>Mode</th>
                  <th>T (s)</th>
                  <th>Sa (g)</th>
                  <th>Mass X (%)</th>
                </tr>
              </thead>
              <tbody>
                {props.spectrumResult ? (
                  props.spectrumResult.periods.map((t, idx) => (
                    <tr key={idx}>
                      <td>{idx + 1}</td>
                      <td>{t.toFixed(3)}</td>
                      <td>{(props.spectrumResult!.pseudo_accelerations[idx] ?? 0).toFixed(3)}</td>
                      <td>{(props.spectrumResult!.participation_ratios[idx] ?? 0).toFixed(1)}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={4} className="empty-cell">
                      Run spectrum analysis to compute modal Sa and SRSS base shear.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "time-history" && (
        <div className="tab-content spectrum-layout">
          <div className="param-grid">
            <label className="field" style={{ minWidth: 118 }}>
              <span>Method</span>
              <select aria-label="Time history method" value={thMethod} onChange={(e) => setThMethod(e.target.value as "newmark" | "hht")} style={{ width: "100%" }}>
                <option value="newmark">Newmark</option>
                <option value="hht">HHT-α (OS)</option>
              </select>
            </label>
            <label className="field"><span>dt (s)</span><input aria-label="Time step dt" value={thDt} onChange={(e) => setThDt(e.target.value)} /></label>
            <label className="field"><span>Duration (s)</span><input aria-label="Duration s" value={thDuration} onChange={(e) => setThDuration(e.target.value)} /></label>
            <label className="field"><span>Damping ξ</span><input aria-label="TH damping ratio" value={thDamping} onChange={(e) => setThDamping(e.target.value)} /></label>
            {thMethod === "hht" && (
              <label className="field"><span>α (OpenSees)</span><input aria-label="HHT alpha OpenSees" value={thAlphaOs} onChange={(e) => setThAlphaOs(e.target.value)} /></label>
            )}
            <button id="btn-run-time-history" type="button" className="btn btn-primary" disabled={Boolean(loading.timeHistory)} onClick={() => void handleRunTimeHistory()}>
              {loading.timeHistory ? "Running..." : "Run Time History"}
            </button>
          </div>
          {thSvg && (
            <div className="chart-box">
              <span className="chart-title">Displacement History ({props.timeHistoryResult?.monitored_joint_id})</span>
              <svg width={thSvg.w} height={thSvg.h} viewBox={`0 0 ${thSvg.w} ${thSvg.h}`}>
                <line x1={thSvg.pad} y1={thSvg.h / 2} x2={thSvg.w - thSvg.pad} y2={thSvg.h / 2} stroke="#475569" />
                <path d={thSvg.path} fill="none" stroke="#38bdf8" strokeWidth={1.8} />
              </svg>
            </div>
          )}
          {props.timeHistoryResult ? (
            <div className="metrics-row metrics-row--wide">
              <div className="metric-box"><span className="metric-label">Peak Disp</span><span className="metric-value">{formatDisp(props.timeHistoryResult.peak_displacement_m, unitSystem)}</span></div>
              <div className="metric-box"><span className="metric-label">Peak Base Shear</span><span className="metric-value">{formatQuantity(props.timeHistoryResult.peak_base_shear_n, "force", unitSystem)} {u.force}</span></div>
              <div className="metric-box"><span className="metric-label">Energy Err</span><span className="metric-value">{(props.timeHistoryResult.max_energy_balance_error * 100).toFixed(4)}%</span></div>
              <div className="metric-box"><span className="metric-label">Solver</span><span className="metric-value">{props.timeHistoryResult.solver_version}</span></div>
            </div>
          ) : (
            <div className="empty-cell">Run direct-integration time history (Newmark or HHT-α) on the current model.</div>
          )}
        </div>
      )}

      {tab === "frf-psd" && (
        <div className="tab-content spectrum-layout">
          <div className="param-grid">
            <label className="field"><span>f min (Hz)</span><input aria-label="FRF min frequency" value={frfMinHz} onChange={(e) => setFrfMinHz(e.target.value)} /></label>
            <label className="field"><span>f max (Hz)</span><input aria-label="FRF max frequency" value={frfMaxHz} onChange={(e) => setFrfMaxHz(e.target.value)} /></label>
            <label className="field"><span>Damping ξ</span><input aria-label="FRF damping ratio" value={frfDamping} onChange={(e) => setFrfDamping(e.target.value)} /></label>
            <label className="field"><span>Input S₀</span><input aria-label="PSD input level" value={psdInputVal} onChange={(e) => setPsdInputVal(e.target.value)} /></label>
            <button id="btn-run-frf-psd" type="button" className="btn btn-primary" disabled={Boolean(loading.frfPsd)} onClick={() => void handleRunFrfPsd()}>
              {loading.frfPsd ? "Running..." : "Run FRF & PSD"}
            </button>
          </div>
          {frfSvg && (
            <div className="chart-box">
              <span className="chart-title">Steady-State FRF |U(f)| ({props.frfResult?.monitored_joint_id})</span>
              <svg width={frfSvg.w} height={frfSvg.h} viewBox={`0 0 ${frfSvg.w} ${frfSvg.h}`}>
                <line x1={frfSvg.pad} y1={frfSvg.h - frfSvg.pad} x2={frfSvg.w - frfSvg.pad} y2={frfSvg.h - frfSvg.pad} stroke="#475569" />
                <path d={frfSvg.path} fill="none" stroke="#f59e0b" strokeWidth={1.8} />
              </svg>
            </div>
          )}
          {(props.frfResult || props.psdResult) ? (
            <div className="metrics-row metrics-row--wide">
              {props.frfResult && (
                <>
                  <div className="metric-box"><span className="metric-label">Resonance f</span><span className="metric-value">{props.frfResult.resonance_frequency_hz.toFixed(2)} Hz</span></div>
                  <div className="metric-box"><span className="metric-label">Peak |U(f)|</span><span className="metric-value">{props.frfResult.peak_magnitude.toExponential(3)} m</span></div>
                </>
              )}
              {props.psdResult && (
                <div className="metric-box"><span className="metric-label">PSD RMS</span><span className="metric-value">{props.psdResult.rms_response.toExponential(3)} m</span></div>
              )}
            </div>
          ) : (
            <div className="empty-cell">Run steady-state frequency response and PSD RMS analysis on the current model.</div>
          )}
        </div>
      )}

      {tab === "sni" && (
        <div className="tab-content spectrum-layout">
          <div className="param-grid">
            <label className="field"><span>Stories</span><input aria-label="SNI stories" value={sniStories} onChange={(e) => setSniStories(e.target.value)} /></label>
            <label className="field"><span>w/story (kN)</span><input aria-label="SNI story weight" value={sniStoryWeight} onChange={(e) => setSniStoryWeight(e.target.value)} /></label>
            <label className="field"><span>h/story (m)</span><input aria-label="SNI story height" value={sniStoryHeight} onChange={(e) => setSniStoryHeight(e.target.value)} /></label>
            <label className="field"><span>SDS (g)</span><input aria-label="SNI SDS" value={sniSds} onChange={(e) => setSniSds(e.target.value)} /></label>
            <label className="field"><span>SD1 (g)</span><input aria-label="SNI SD1" value={sniSd1} onChange={(e) => setSniSd1(e.target.value)} /></label>
            <label className="field"><span>R</span><input aria-label="SNI R" value={sniR} onChange={(e) => setSniR(e.target.value)} /></label>
            <button id="btn-run-sni-seismic" type="button" className="btn btn-primary" disabled={Boolean(loading.sniSeismic)} onClick={() => void handleRunSniSeismic()}>
              {loading.sniSeismic ? "Running..." : "Run SNI 1726 Seismic"}
            </button>
            <button id="btn-run-sni-extra" type="button" className="btn" disabled={Boolean(loading.sniExtra)} onClick={() => void handleRunSniConcreteAndSteel()}>
              {loading.sniExtra ? "Checking..." : "Check SNI 2847 / 7860"}
            </button>
          </div>
          {(sniConcreteTrace || sniSteelTrace) && (
            <div className="metrics-row metrics-row--wide">
              {sniConcreteTrace && (
                <div className="metric-box">
                  <span className="metric-label">SNI 2847:2019 Beam</span>
                  <span className="metric-value">{sniConcreteTrace.status} (D/C {sniConcreteTrace.utilization_ratio.toFixed(3)})</span>
                </div>
              )}
              {sniSteelTrace && (
                <div className="metric-box">
                  <span className="metric-label">SNI 7860:2020 SMF</span>
                  <span className="metric-value">{sniSteelTrace.status} (D/C {sniSteelTrace.utilization_ratio.toFixed(3)})</span>
                </div>
              )}
            </div>
          )}
          {props.sniSeismicResult ? (
            <>
              <div className="metrics-row metrics-row--wide">
                <div className="metric-box"><span className="metric-label">Period Tₐ</span><span className="metric-value">{props.sniSeismicResult.approximate_period_s.toFixed(3)} s</span></div>
                <div className="metric-box"><span className="metric-label">Governing Cₛ</span><span className="metric-value">{props.sniSeismicResult.cs_governing.toFixed(4)}</span></div>
                <div className="metric-box"><span className="metric-label">Base Shear V</span><span className="metric-value">{props.sniSeismicResult.base_shear_kn.toFixed(1)} kN</span></div>
                <div className="metric-box"><span className="metric-label">Total W</span><span className="metric-value">{props.sniSeismicResult.total_weight_kn.toFixed(0)} kN</span></div>
              </div>
              <div className="muted-note" style={{ fontSize: "0.75rem" }}>
                <strong>Clause:</strong> {props.sniSeismicResult.governing_clause}
              </div>
              <div className="compact-table-wrap">
                <table className="data-table" aria-label="SNI 1726 story forces">
                  <thead><tr><th>Story</th><th>W (kN)</th><th>hₓ (m)</th><th>Fₓ (kN)</th><th>Vₓ (kN)</th></tr></thead>
                  <tbody>
                    {props.sniSeismicResult.stories.map((st) => (
                      <tr key={st.story}>
                        <td>{st.story}</td>
                        <td>{st.weight_kn.toFixed(0)}</td>
                        <td>{st.cumulative_height_m.toFixed(1)}</td>
                        <td>{st.force_kn.toFixed(1)}</td>
                        <td>{st.story_shear_kn.toFixed(1)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <div className="empty-cell">Run SNI 1726:2019 Equivalent Lateral Force base shear &amp; vertical distribution check.</div>
          )}
        </div>
      )}

      {tab === "p-delta" && (
        <div className="tab-content">
          <div className="inline-controls">
            <label className="field field-inline">
              <span>Load Factor</span>
              <input
                aria-label="P-Delta load factor"
                value={loadFactor}
                onChange={(e) => setLoadFactor(e.target.value)}
                style={{ width: 80 }}
              />
            </label>
            <button
              id="btn-run-pdelta"
              type="button"
              className="btn btn-primary"
              disabled={Boolean(loading.pdelta)}
              onClick={() => void handleRunPDelta()}
            >
              {loading.pdelta ? "Running..." : "Run P-Delta"}
            </button>
          </div>

          {props.pDeltaResult ? (
            <div className="metrics-row metrics-row--wide">
              <div className="metric-box">
                <span className="metric-label">Converged</span>
                <span className="metric-value">
                  {props.pDeltaResult.converged ? "Yes" : "No"} ({props.pDeltaResult.iterations} iter)
                </span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Max Disp (P-Delta)</span>
                <span className="metric-value">{formatDisp(props.pDeltaResult.roof_displacement, unitSystem)}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Max Disp (Linear)</span>
                <span className="metric-value">{formatDisp(props.pDeltaResult.linear_max_displacement, unitSystem)}</span>
              </div>
              <div className="metric-box">
                <span className="metric-label">Amplification</span>
                <span className="metric-value">{props.pDeltaResult.amplification.toFixed(4)}x</span>
              </div>
            </div>
          ) : (
            <div className="empty-cell">Run P-Delta to evaluate second-order geometric amplification.</div>
          )}
        </div>
      )}

      {tab === "pushover" && (
        <div className="tab-content spectrum-layout">
          <div className="inline-controls">
            <label className="field field-inline">
              <span>Steps</span>
              <input
                aria-label="Pushover steps"
                value={pushSteps}
                onChange={(e) => setPushSteps(e.target.value)}
                style={{ width: 70 }}
              />
            </label>
            <button
              id="btn-run-pushover"
              type="button"
              className="btn btn-primary"
              disabled={Boolean(loading.pushover)}
              onClick={() => void handleRunPushover()}
            >
              {loading.pushover ? "Running..." : "Run Pushover"}
            </button>
          </div>

          {pushoverSvg && (
            <div className="chart-box">
              <span className="chart-title">Base Shear vs Roof Drift (%)</span>
              <svg width={pushoverSvg.w} height={pushoverSvg.h} viewBox={`0 0 ${pushoverSvg.w} ${pushoverSvg.h}`}>
                <line
                  x1={pushoverSvg.pad}
                  y1={pushoverSvg.h - pushoverSvg.pad}
                  x2={pushoverSvg.w - pushoverSvg.pad}
                  y2={pushoverSvg.h - pushoverSvg.pad}
                  stroke="#475569"
                />
                <line
                  x1={pushoverSvg.pad}
                  y1={pushoverSvg.pad}
                  x2={pushoverSvg.pad}
                  y2={pushoverSvg.h - pushoverSvg.pad}
                  stroke="#475569"
                />
                <path d={pushoverSvg.path} fill="none" stroke="#34d399" strokeWidth={2} />
              </svg>
            </div>
          )}

          <div className="compact-table-wrap">
            <table className="data-table" id="pushover-table">
              <thead>
                <tr>
                  <th>Step</th>
                  <th>Roof Disp ({u.disp})</th>
                  <th>Drift (%)</th>
                  <th>Base Shear ({u.force})</th>
                </tr>
              </thead>
              <tbody>
                {props.pushoverResult ? (
                  props.pushoverResult.roof_displacements.map((disp, idx) => (
                    <tr key={idx}>
                      <td>{idx}</td>
                      <td>{formatDisp(disp, unitSystem)}</td>
                      <td>{((disp / modelHeight) * 100).toFixed(3)}</td>
                      <td>
                        {formatQuantity(props.pushoverResult!.base_shears[idx] ?? 0, "force", unitSystem)}
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={4} className="empty-cell">
                      Run pushover to generate base shear vs roof drift curve.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "design" && (
        <div className="tab-content split-tables">
          <div>
            <div className="inline-controls">
              <button
                id="btn-run-steel"
                type="button"
                className="btn btn-primary"
                disabled={Boolean(loading.steel)}
                onClick={() => void handleRunSteel()}
              >
                {loading.steel ? "Checking..." : "Run AISC 360 Steel Check"}
              </button>
              {steelNote && <span className="muted-note">{steelNote}</span>}
            </div>
            <div className="compact-table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Member</th>
                    <th>Axial ({u.force})</th>
                    <th>Moment ({u.moment})</th>
                    <th>D/C</th>
                    <th>Axial Ratio</th>
                    <th>Moment Ratio</th>
                    <th>Shear Ratio</th>
                    <th>Equation</th>
                    <th>φPn / φMn / φVn</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {props.steelChecks.length > 0 ? (
                    props.steelChecks.map((c) => (
                      <tr key={c.member_id}>
                        <td>{c.member_id}</td>
                        <td>{formatQuantity(c.axial_demand, "force", unitSystem)}</td>
                        <td>{formatQuantity(c.moment_demand, "moment", unitSystem)}</td>
                        <td>{formatNumber(c.ratio)}</td>
                        <td>{formatNumber(c.axial_ratio ?? 0)}</td>
                        <td>{formatNumber(c.moment_ratio ?? 0)}</td>
                        <td>{formatNumber(c.shear_ratio ?? 0)}</td>
                        <td>{c.governing_equation ?? "--"}</td>
                        <td>{formatQuantity(c.phi_pn ?? 0, "force", unitSystem)} / {formatQuantity(c.phi_mn ?? 0, "moment", unitSystem)} / {formatQuantity(c.phi_vn ?? 0, "force", unitSystem)}</td>
                        <td>
                          <span
                            className={`status-chip ${
                              c.status === "PASS" ? "status-chip--pass" : "status-chip--fail"
                            }`}
                          >
                            {c.status}
                          </span>
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={5} className="empty-cell">
                        No steel checks run yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <div>
            <div className="param-grid">
              <label className="field">
                <span>Member</span>
                <select
                  aria-label="Concrete member"
                  value={rcMember}
                  onChange={(e) => setRcMember(e.target.value)}
                >
                  {model.frames.map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.id}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>b ({u.length})</span>
                <input aria-label="Concrete width" value={rcWidth} onChange={(e) => setRcWidth(e.target.value)} />
              </label>
              <label className="field">
                <span>h ({u.length})</span>
                <input aria-label="Concrete depth" value={rcHeight} onChange={(e) => setRcHeight(e.target.value)} />
              </label>
              <label className="field">
                <span>f&apos;c (MPa)</span>
                <input aria-label="Concrete fc" value={rcFc} onChange={(e) => setRcFc(e.target.value)} />
              </label>
              <label className="field">
                <span>fy (MPa)</span>
                <input aria-label="Concrete fy" value={rcFy} onChange={(e) => setRcFy(e.target.value)} />
              </label>
              <button
                id="btn-run-concrete"
                type="button"
                className="btn btn-primary"
                disabled={Boolean(loading.concrete)}
                onClick={() => void handleRunConcrete()}
              >
                {loading.concrete ? "Checking..." : "Run ACI 318-19"}
              </button>
            </div>
            <div className="compact-table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Member</th>
                    <th>As,req ({u.rebar_area})</th>
                    <th>Stirrup s</th>
                    <th>Flex D/C</th>
                    <th>Shear D/C</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {props.concreteChecks.length > 0 ? (
                    props.concreteChecks.map((c) => (
                      <tr key={c.member_id}>
                        <td>{c.member_id}</td>
                        <td>{formatRebarArea(c.required_flexural_steel, unitSystem)}</td>
                        <td>
                          {c.shear_stirrups_spacing > 0
                            ? `${(c.shear_stirrups_spacing * 1000).toFixed(0)} mm`
                            : "None"}
                        </td>
                        <td>{c.flexure_ratio.toFixed(2)}</td>
                        <td>{c.shear_ratio.toFixed(2)}</td>
                        <td>
                          <span
                            className={`status-chip ${
                              c.status === "PASS" ? "status-chip--pass" : "status-chip--fail"
                            }`}
                          >
                            {c.status}
                          </span>
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={6} className="empty-cell">
                        No RC concrete checks run yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

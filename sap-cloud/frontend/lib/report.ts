import {
  type ConcreteCheck,
  type DesignCheck,
  envelopeDemandsFromStations,
  type LinearStaticResult,
  type ModalResult,
  type PDeltaResult,
  type PSDResult,
  type PushoverResult,
  type SniSeismicResult,
  type SpectrumResult,
  type SteadyStateResult,
  type StructuralModelPayload,
  type TimeHistoryResult,
} from "./api";
import { memberLocalAxes } from "./geometry";
import {
  type DisplayUnitSystem,
  formatDisp,
  formatNumber,
  formatQuantity,
  formatRebarArea,
  UNIT_LABELS,
} from "./units";

export interface ReportInput {
  model: StructuralModelPayload;
  unitSystem: DisplayUnitSystem;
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
  provider: string;
  citations: string[];
  generatedAt?: string;
}

export function buildCalculationReport(input: ReportInput): string {
  const { model, unitSystem } = input;
  const u = UNIT_LABELS[unitSystem];
  const dateStr = input.generatedAt ?? new Date().toISOString().slice(0, 19).replace("T", " ") + " UTC";
  const lines: string[] = [];

  lines.push(`# SAP Cloud — Structural Calculation Report`);
  lines.push("");
  lines.push(`- **Model:** ${model.name}`);
  lines.push(`- **Generated:** ${dateStr}`);
  lines.push(`- **Display Unit System:** ${unitSystem} (internal solver units: canonical SI — N, m, kg, s, K)`);
  lines.push("");

  // 1. Model Geometry
  lines.push("## 1. Model Geometry & Loads");
  lines.push("");
  lines.push(`### Joints (${u.length})`);
  lines.push(`| ID | X (${u.length}) | Y (${u.length}) | Z (${u.length}) | Restraint |`);
  lines.push("| --- | --- | --- | --- | --- |");
  for (const j of model.joints) {
    lines.push(
      `| ${j.id} | ${formatQuantity(j.position[0], "length", unitSystem)} | ${formatQuantity(j.position[1], "length", unitSystem)} | ${formatQuantity(j.position[2], "length", unitSystem)} | ${j.restraint_id ?? "FREE"} |`,
    );
  }
  lines.push("");

  const jointMap = new Map(model.joints.map((j) => [j.id, j]));
  const secMap = new Map(model.frame_sections.map((s) => [s.id, s]));

  lines.push(`### Frames`);
  lines.push(`| ID | Joint I | Joint J | Section | Length (${u.length}) |`);
  lines.push("| --- | --- | --- | --- | --- |");
  for (const f of model.frames) {
    const ji = jointMap.get(f.joint_i_id);
    const jj = jointMap.get(f.joint_j_id);
    const L = ji && jj ? memberLocalAxes(ji.position, jj.position).length : 0;
    const sec = secMap.get(f.section_id);
    const secLabel = sec?.designation ?? f.section_id;
    lines.push(`| ${f.id} | ${f.joint_i_id} | ${f.joint_j_id} | ${secLabel} | ${formatQuantity(L, "length", unitSystem)} |`);
  }
  lines.push("");

  lines.push("### Frame Sections");
  lines.push("| ID | Kind | Designation / Dimensions |");
  lines.push("| --- | --- | --- |");
  for (const s of model.frame_sections) {
    const desc =
      s.designation ??
      (s.kind === "rectangular"
        ? `${formatQuantity(s.width ?? 0, "length", unitSystem)} x ${formatQuantity(s.height ?? 0, "length", unitSystem)} ${u.length}`
        : s.kind === "circular"
          ? `D = ${formatQuantity(s.diameter ?? 0, "length", unitSystem)} ${u.length}`
          : s.id);
    lines.push(`| ${s.id} | ${s.kind} | ${desc} |`);
  }
  lines.push("");

  const fls = model.frame_loads ?? [];
  const jls = model.joint_loads ?? [];
  const als = model.area_loads ?? [];
  lines.push("### Loads");
  if (!fls.length && !jls.length && !als.length) {
    lines.push("_No explicit loads defined (check pattern self-weight multipliers)._");
  } else {
    if (fls.length) {
      lines.push("| ID | Frame | Pattern | Type | Dir | Position | Value |");
      lines.push("| --- | --- | --- | --- | --- | --- | --- |");
      for (const fl of fls) {
        const val = fl.values[0] ?? 0;
        const kind = fl.type === "point" ? "force" : "force_per_length";
        const unitLbl = fl.type === "point" ? u.force : u.force_per_length;
        const pos = fl.relative_positions[0] ?? 0;
        lines.push(`| ${fl.id} | ${fl.frame_id} | ${fl.pattern_id} | ${fl.type} | ${fl.direction} | ${pos.toFixed(2)} | ${formatQuantity(val, kind, unitSystem)} ${unitLbl} |`);
      }
      lines.push("");
    }
    if (jls.length) {
      lines.push(`| ID | Joint | Pattern | FX (${u.force}) | FY (${u.force}) | FZ (${u.force}) |`);
      lines.push("| --- | --- | --- | --- | --- | --- |");
      for (const jl of jls) {
        lines.push(
          `| ${jl.id} | ${jl.joint_id} | ${jl.pattern_id} | ${formatQuantity(jl.values[0], "force", unitSystem)} | ${formatQuantity(jl.values[1], "force", unitSystem)} | ${formatQuantity(jl.values[2], "force", unitSystem)} |`,
        );
      }
      lines.push("");
    }
    if (als.length) {
      lines.push(`| ID | Area | Pattern | Dir | Value (${u.force_per_area}) |`);
      lines.push("| --- | --- | --- | --- | --- |");
      for (const al of als) {
        lines.push(`| ${al.id} | ${al.area_id} | ${al.pattern_id} | ${al.direction} | ${formatQuantity(al.value, "force_per_area", unitSystem)} |`);
      }
      lines.push("");
    }
  }

  // 2. Analysis Summary
  lines.push("## 2. Analysis Summary");
  lines.push("");

  lines.push("### Linear Static");
  if (!input.staticResult) {
    lines.push("_Not run_");
  } else {
    const sr = input.staticResult;
    lines.push(`- **Load Case:** ${sr.load_case_id ?? "Default (all patterns)"}`);
    lines.push(`- **Max Displacement:** ${formatDisp(sr.max_displacement_m, unitSystem)} at ${sr.max_displacement_joint ?? "--"}`);
    lines.push("");
    const env = envelopeDemandsFromStations(sr.member_stations);
    lines.push(`| Frame | P i-end (${u.force}) | V3 i-end (${u.force}) | M2 i-end (${u.moment}) | M3 i-end (${u.moment}) | Env |M| (${u.moment}) | Env |V| (${u.force}) |`);
    lines.push("| --- | --- | --- | --- | --- | --- | --- |");
    for (const f of model.frames) {
      const fv = sr.member_forces[f.id] ?? [0, 0, 0, 0, 0, 0];
      const d = env[f.id] ?? { axial: 0, moment: 0, shear: 0 };
      lines.push(
        `| ${f.id} | ${formatQuantity(fv[0], "force", unitSystem)} | ${formatQuantity(fv[2], "force", unitSystem)} | ${formatQuantity(fv[4], "moment", unitSystem)} | ${formatQuantity(fv[5], "moment", unitSystem)} | ${formatQuantity(d.moment, "moment", unitSystem)} | ${formatQuantity(d.shear, "force", unitSystem)} |`,
      );
    }
  }
  lines.push("");

  lines.push("### Modal Analysis");
  if (!input.modalResult || !input.modalResult.frequencies.length) {
    lines.push("_Not run_");
  } else {
    lines.push("| Mode | Period T (s) | Frequency f (Hz) | Mass Participation X (%) |");
    lines.push("| --- | --- | --- | --- |");
    input.modalResult.frequencies.forEach((f, idx) => {
      lines.push(
        `| ${idx + 1} | ${(input.modalResult!.periods[idx] ?? 0).toFixed(3)} | ${f.toFixed(2)} | ${(input.modalResult!.participation_ratios[idx] ?? 0).toFixed(1)} |`,
      );
    });
  }
  lines.push("");

  lines.push("### Response Spectrum");
  if (!input.spectrumResult) {
    lines.push("_Not run_");
  } else {
    const sp = input.spectrumResult;
    if (sp.parameters) {
      lines.push(`- **Parameters:** SDS = ${sp.parameters.sds}, SD1 = ${sp.parameters.sd1}, TL = ${sp.parameters.tl} s, R = ${sp.parameters.r}, Ie = ${sp.parameters.ie}`);
    }
    lines.push(`- **SRSS Base Shear:** ${formatQuantity(sp.srss_base_shear, "force", unitSystem)} ${u.force}`);
  }
  lines.push("");

  lines.push("### P-Delta Analysis");
  if (!input.pDeltaResult) {
    lines.push("_Not run_");
  } else {
    const pd = input.pDeltaResult;
    lines.push(`- **Converged:** ${pd.converged ? "Yes" : "No"} (${pd.iterations} iterations)`);
    lines.push(`- **Max Displacement:** ${formatDisp(pd.roof_displacement, unitSystem)} (linear: ${formatDisp(pd.linear_max_displacement, unitSystem)})`);
    lines.push(`- **Amplification Factor:** ${pd.amplification.toFixed(4)}x`);
  }
  lines.push("");

  lines.push(`### Nonlinear Static Pushover`);
  if (!input.pushoverResult) {
    lines.push("_Not run_");
  } else {
    const po = input.pushoverResult;
    const maxV = po.base_shears.length ? Math.max(...po.base_shears) : 0;
    const maxD = po.roof_displacements.length ? Math.max(...po.roof_displacements) : 0;
    lines.push(`- **Converged:** ${po.converged ? "Yes" : "No"} (${po.base_shears.length} points)`);
    lines.push(`- **Peak Base Shear:** ${formatQuantity(maxV, "force", unitSystem)} ${u.force} at ${formatDisp(maxD, unitSystem)}`);
  }
  lines.push("");

  if (input.timeHistoryResult) {
    const th = input.timeHistoryResult;
    lines.push("### Direct-Integration Time History");
    lines.push(`- **Method / Solver:** ${th.method} (\`${th.solver_version}\`)`);
    lines.push(`- **Peak Displacement:** ${formatDisp(th.peak_displacement_m, unitSystem)} at ${th.monitored_joint_id}`);
    lines.push(`- **Peak Base Shear:** ${formatQuantity(th.peak_base_shear_n, "force", unitSystem)} ${u.force}`);
    lines.push(`- **Energy Balance Error:** ${(th.max_energy_balance_error * 100).toFixed(4)}%`);
    lines.push("");
  }

  if (input.frfResult || input.psdResult) {
    lines.push("### Frequency-Domain (FRF / PSD)");
    if (input.frfResult) {
      lines.push(`- **FRF Resonance:** ${input.frfResult.resonance_frequency_hz.toFixed(2)} Hz (peak magnitude ${input.frfResult.peak_magnitude.toExponential(3)} m)`);
    }
    if (input.psdResult) {
      lines.push(`- **PSD RMS Response:** ${input.psdResult.rms_response.toExponential(3)} m (peak at ${input.psdResult.peak_psd_frequency_hz.toFixed(2)} Hz)`);
    }
    lines.push("");
  }

  // 3. Design Checks
  lines.push("## 3. Design Checks");
  lines.push("");
  lines.push("### Steel (AISC 360-16 LRFD)");
  if (!input.steelChecks.length) {
    lines.push("_Not run_");
  } else {
    lines.push("_Note: LRFD axial compression/tension, flexure/LTB, shear, and H1-1a/H1-1b interaction checks are used where optional length/Lb data are available._");
    lines.push("");
    lines.push(`| Member | Axial (${u.force}) | Moment (${u.moment}) | D/C | Axial Ratio | Moment Ratio | Shear Ratio | Equation | φPn (${u.force}) | φMn (${u.moment}) | φVn (${u.force}) | Status |`);
    lines.push("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |");
    for (const c of input.steelChecks) {
      lines.push(
        `| ${c.member_id} | ${formatQuantity(c.axial_demand, "force", unitSystem)} | ${formatQuantity(c.moment_demand, "moment", unitSystem)} | ${formatNumber(c.ratio)} | ${formatNumber(c.axial_ratio ?? 0)} | ${formatNumber(c.moment_ratio ?? 0)} | ${formatNumber(c.shear_ratio ?? 0)} | ${c.governing_equation ?? "--"} | ${formatQuantity(c.phi_pn ?? 0, "force", unitSystem)} | ${formatQuantity(c.phi_mn ?? 0, "moment", unitSystem)} | ${formatQuantity(c.phi_vn ?? 0, "force", unitSystem)} | ${c.status} |`,
      );
    }
  }
  lines.push("");

  lines.push("### Reinforced Concrete (ACI 318-19)");
  if (!input.concreteChecks.length) {
    lines.push("_Not run_");
  } else {
    lines.push(`| Member | As,req (${u.rebar_area}) | Stirrup s | Flexure Ratio | Shear Ratio | Governing | Status |`);
    lines.push("| --- | --- | --- | --- | --- | --- | --- |");
    for (const c of input.concreteChecks) {
      const sTxt = c.shear_stirrups_spacing > 0 ? `${(c.shear_stirrups_spacing * 1000).toFixed(0)} mm` : "None";
      lines.push(
        `| ${c.member_id} | ${formatRebarArea(c.required_flexural_steel, unitSystem)} | ${sTxt} | ${c.flexure_ratio.toFixed(2)} | ${c.shear_ratio.toFixed(2)} | ${c.biaxial_ratio.toFixed(2)} | ${c.status} |`,
      );
    }
  }
  lines.push("");

  if (input.sniSeismicResult) {
    const sn = input.sniSeismicResult;
    lines.push(`### Indonesian Seismic (${sn.code_name}:${sn.code_edition})`);
    lines.push(`- **Total Weight W:** ${sn.total_weight_kn.toFixed(1)} kN | **Height h_n:** ${sn.total_height_m.toFixed(1)} m`);
    lines.push(`- **Period T_a:** ${sn.approximate_period_s.toFixed(3)} s | **Governing C_s:** ${sn.cs_governing.toFixed(4)} | **Base Shear V:** ${sn.base_shear_kn.toFixed(1)} kN`);
    lines.push(`- **Governing Clause:** ${sn.governing_clause}`);
    lines.push("");
    lines.push("| Story | W (kN) | h_x (m) | F_x (kN) | V_x (kN) |");
    lines.push("| --- | --- | --- | --- | --- |");
    for (const st of sn.stories) {
      lines.push(`| ${st.story} | ${st.weight_kn.toFixed(1)} | ${st.cumulative_height_m.toFixed(1)} | ${st.force_kn.toFixed(1)} | ${st.story_shear_kn.toFixed(1)} |`);
    }
    lines.push("");
  }

  // 4. Provenance & Known Limitations
  lines.push("## 4. Provenance");
  lines.push("");
  if (input.staticResult) {
    const sr = input.staticResult;
    if (sr.model_hash) lines.push(`- **Model Hash (SHA-256):** \`${sr.model_hash}\``);
    if (sr.solver_version) lines.push(`- **Solver Version:** \`${sr.solver_version}\``);
    if (sr.units) lines.push(`- **Solver Units:** ${sr.units}`);
    if (sr.equilibrium_residual !== undefined) {
      lines.push(`- **Relative Equilibrium Residual:** ${sr.equilibrium_residual.toExponential(3)}`);
    }
    if (sr.timestamp_utc) lines.push(`- **Run Timestamp (UTC):** ${sr.timestamp_utc}`);
    const restrainedJoints = model.joints.filter((j) => j.restraint_id);
    if (restrainedJoints.length > 0 && sr.reactions) {
      lines.push("");
      lines.push(`### Support Reactions (${u.force}, ${u.moment})`);
      lines.push(`| Joint | FX | FY | FZ | MX | MY | MZ |`);
      lines.push("| --- | --- | --- | --- | --- | --- | --- |");
      for (const j of restrainedJoints) {
        const rv = sr.reactions[j.id] ?? [0, 0, 0, 0, 0, 0];
        lines.push(
          `| ${j.id} | ${formatQuantity(rv[0], "force", unitSystem)} | ${formatQuantity(rv[1], "force", unitSystem)} | ${formatQuantity(rv[2], "force", unitSystem)} | ${formatQuantity(rv[3], "moment", unitSystem)} | ${formatQuantity(rv[4], "moment", unitSystem)} | ${formatQuantity(rv[5], "moment", unitSystem)} |`,
        );
      }
      lines.push("");
    }
  }
  lines.push(`- **Agent Provider:** ${input.provider}`);
  lines.push(`- **Citations:** ${input.citations.length ? input.citations.join("; ") : "6-DOF Direct Stiffness Sparse Solver"}`);
  lines.push("- All numeric results come from the SAP Cloud 6-DOF solver; no values are estimated by the AI.");
  lines.push("");
  lines.push("### Known Limitations");
  lines.push("- Euler-Bernoulli small-deflection theory is used for frame elements (shear deformation not included in Milestone M1).");
  lines.push("- Advanced nonlinear direct-integration (HHT-alpha), steady-state frequency response, PSD analysis, and edition-pinned Indonesian SNI code checks are scheduled for subsequent milestones.");
  lines.push("- This automated report does not replace review and approval by a licensed structural engineer.");
  lines.push("");

  return lines.join("\n");
}

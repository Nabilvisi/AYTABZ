"use client";

import { useEffect, useState } from "react";

import type {
  ConcreteCheck,
  DesignCheck,
  StructuralModelPayload,
} from "../../lib/api";
import { memberLocalAxes } from "../../lib/geometry";
import {
  addCombination,
  addArea,
  addFrame,
  addJoint,
  createLrfdCombinationPresets,
  deleteCombination,
  updateCombinationFactor,
  deleteArea,
  deleteFrame,
  deleteJoint,
  updateAreaLoadValue,
  updateFrameLoadDirection,
  updateFrameLoadPosition,
  updateFrameLoadValue,
  updateFrameSection,
  updateJointCoord,
  updateJointLoadComponent,
  updateJointRestraint,
  updateSectionDesignation,
  updateSectionDimension,
} from "../../lib/modelEdit";
import { W_SHAPE_DESIGNATIONS } from "../../lib/sections";
import {
  type DisplayUnitSystem,
  formatNumber,
  formatQuantity,
  formatRebarArea,
  toSiInput,
  UNIT_LABELS,
} from "../../lib/units";
import type { QuantityKind } from "../../lib/unit-conversion";

type TableSubTab = "joints" | "frames" | "areas" | "sections" | "loads" | "combinations" | "design";

interface NumericCellProps {
  ariaLabel: string;
  siValue: number;
  kind: QuantityKind;
  unitSystem: DisplayUnitSystem;
  onCommit: (siVal: number) => void;
}

function NumericCell({ ariaLabel, siValue, kind, unitSystem, onCommit }: NumericCellProps) {
  const formatted = formatQuantity(siValue, kind, unitSystem);
  const [draft, setDraft] = useState(formatted);

  useEffect(() => {
    setDraft(formatted);
  }, [formatted]);

  function commit() {
    const nextSi = toSiInput(draft, kind, unitSystem);
    if (nextSi === null) {
      setDraft(formatted);
      return;
    }
    if (Math.abs(nextSi - siValue) > 1e-12) {
      onCommit(nextSi);
    }
  }

  return (
    <input
      type="text"
      aria-label={ariaLabel}
      className="cell-input"
      value={draft}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === "Enter") {
          (e.currentTarget as HTMLInputElement).blur();
        }
      }}
    />
  );
}

function FactorCell({
  ariaLabel,
  value,
  onCommit,
}: {
  ariaLabel: string;
  value: number;
  onCommit: (factor: number) => void;
}) {
  const formatted = String(value);
  const [draft, setDraft] = useState(formatted);

  useEffect(() => {
    setDraft(formatted);
  }, [formatted]);

  function commit() {
    const trimmed = draft.trim();
    const next = trimmed === "" ? 0 : Number(trimmed);
    if (!Number.isFinite(next)) {
      setDraft(formatted);
      return;
    }
    if (next !== value) onCommit(next);
  }

  return (
    <input
      type="number"
      step="0.01"
      aria-label={ariaLabel}
      className="cell-input"
      value={draft}
      onChange={(event) => setDraft(event.target.value)}
      onBlur={commit}
      onKeyDown={(event) => {
        if (event.key === "Enter") event.currentTarget.blur();
      }}
    />
  );
}

interface DatabaseTablesProps {
  model: StructuralModelPayload;
  unitSystem: DisplayUnitSystem;
  selectedMember: string;
  designChecksById: Record<string, DesignCheck>;
  steelChecks: DesignCheck[];
  concreteChecks: ConcreteCheck[];
  onSelectMember: (id: string) => void;
  onModelEdit: (next: StructuralModelPayload) => void;
}

export default function DatabaseTables({
  model,
  unitSystem,
  selectedMember,
  designChecksById,
  steelChecks,
  concreteChecks,
  onSelectMember,
  onModelEdit,
}: DatabaseTablesProps) {
  const [tab, setTab] = useState<TableSubTab>("frames");
  const u = UNIT_LABELS[unitSystem];
  const jointMap = new Map(model.joints.map((j) => [j.id, j]));
  const sectionMap = new Map(model.frame_sections.map((s) => [s.id, s]));
  const frameLoads = model.frame_loads ?? [];
  const jointLoads = model.joint_loads ?? [];
  const areaLoads = model.area_loads ?? [];

  return (
    <div className="panel-body">
      <div className="subtabs" role="tablist" aria-label="Database table tabs">
        {([
          ["joints", `Joints (${model.joints.length})`],
          ["frames", `Frames (${model.frames.length})`],
          ["areas", `Areas (${(model.areas ?? []).length})`],
          ["sections", `Sections (${model.frame_sections.length})`],
          ["loads", `Loads (${frameLoads.length + jointLoads.length + areaLoads.length})`],
          ["combinations", `Combinations (${(model.combinations ?? []).length})`],
          ["design", "Design Results"],
        ] as [TableSubTab, string][]).map(([id, label]) => (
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

      {tab === "joints" && (
        <div className="compact-table-wrap">
          <button type="button" className="btn" onClick={() => onModelEdit(addJoint(model))}>+ Add Joint</button>
          <table className="data-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>X ({u.length})</th>
                <th>Y ({u.length})</th>
                <th>Z ({u.length})</th>
                <th>Restraint</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {model.joints.map((j) => (
                <tr key={j.id}>
                  <td>{j.id}</td>
                  <td>
                    <NumericCell
                      ariaLabel={`Joint ${j.id} X`}
                      siValue={j.position[0]}
                      kind="length"
                      unitSystem={unitSystem}
                      onCommit={(v) => onModelEdit(updateJointCoord(model, j.id, 0, v))}
                    />
                  </td>
                  <td><button type="button" className="btn" onClick={() => onModelEdit(deleteJoint(model, j.id))}>Delete</button></td>
                  <td>
                    <NumericCell
                      ariaLabel={`Joint ${j.id} Y`}
                      siValue={j.position[1]}
                      kind="length"
                      unitSystem={unitSystem}
                      onCommit={(v) => onModelEdit(updateJointCoord(model, j.id, 1, v))}
                    />
                  </td>
                  <td>
                    <NumericCell
                      ariaLabel={`Joint ${j.id} Z`}
                      siValue={j.position[2]}
                      kind="length"
                      unitSystem={unitSystem}
                      onCommit={(v) => onModelEdit(updateJointCoord(model, j.id, 2, v))}
                    />
                  </td>
                  <td>
                    <select
                      aria-label={`Joint ${j.id} restraint`}
                      className="cell-select"
                      value={j.restraint_id ?? ""}
                      onChange={(e) => onModelEdit(updateJointRestraint(model, j.id, e.target.value || null))}
                    >
                      <option value="">FREE</option>
                      {model.restraints.map((r) => (
                        <option key={r.id} value={r.id}>
                          {r.id}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "frames" && (
        <div className="compact-table-wrap">
          <button type="button" className="btn" onClick={() => onModelEdit(addFrame(model))}>+ Add Frame</button>
          <table className="data-table" id="member-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>I</th>
                <th>J</th>
                <th>Section</th>
                <th>Length ({u.length})</th>
                <th>D/C</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {model.frames.map((frame) => {
                const ji = jointMap.get(frame.joint_i_id);
                const jj = jointMap.get(frame.joint_j_id);
                const L = ji && jj ? memberLocalAxes(ji.position, jj.position).length : 0;
                const check = designChecksById[frame.id];
                return (
                  <tr
                    key={frame.id}
                    onClick={() => onSelectMember(frame.id)}
                    className={selectedMember === frame.id ? "is-selected" : undefined}
                  >
                    <td>{frame.id}</td>
                    <td>{frame.joint_i_id}</td>
                    <td>{frame.joint_j_id}</td>
                    <td onClick={(e) => e.stopPropagation()}>
                      <select
                        aria-label={`Frame ${frame.id} section`}
                        className="cell-select"
                        value={frame.section_id}
                        onChange={(e) => onModelEdit(updateFrameSection(model, frame.id, e.target.value))}
                      >
                        {model.frame_sections.map((sec) => (
                          <option key={sec.id} value={sec.id}>
                            {sec.designation ?? sec.id}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>{formatQuantity(L, "length", unitSystem)}</td>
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
                    <td onClick={(e) => e.stopPropagation()}><button type="button" className="btn" onClick={() => onModelEdit(deleteFrame(model, frame.id))}>Delete</button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {tab === "sections" && (
        <div className="compact-table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Kind</th>
                <th>Material</th>
                <th>Profile / Dimensions ({u.length})</th>
              </tr>
            </thead>
            <tbody>
              {model.frame_sections.map((sec) => (
                <tr key={sec.id}>
                  <td>{sec.id}</td>
                  <td>{sec.kind}</td>
                  <td>{sec.material_id}</td>
                  <td>
                    {sec.kind === "w_shape" ? (
                      <select
                        aria-label={`Section ${sec.id} designation`}
                        className="cell-select"
                        value={(sec.designation ?? "W12X40").toUpperCase()}
                        onChange={(e) => onModelEdit(updateSectionDesignation(model, sec.id, e.target.value))}
                      >
                        {W_SHAPE_DESIGNATIONS.map((d) => (
                          <option key={d} value={d}>
                            {d}
                          </option>
                        ))}
                      </select>
                    ) : sec.kind === "rectangular" ? (
                      <div className="inline-dims">
                        <span>b:</span>
                        <NumericCell
                          ariaLabel={`Section ${sec.id} width`}
                          siValue={sec.width ?? 0.2}
                          kind="length"
                          unitSystem={unitSystem}
                          onCommit={(v) => onModelEdit(updateSectionDimension(model, sec.id, "width", v))}
                        />
                        <span>h:</span>
                        <NumericCell
                          ariaLabel={`Section ${sec.id} height`}
                          siValue={sec.height ?? 0.2}
                          kind="length"
                          unitSystem={unitSystem}
                          onCommit={(v) => onModelEdit(updateSectionDimension(model, sec.id, "height", v))}
                        />
                      </div>
                    ) : sec.kind === "circular" ? (
                      <div className="inline-dims">
                        <span>D:</span>
                        <NumericCell
                          ariaLabel={`Section ${sec.id} diameter`}
                          siValue={sec.diameter ?? 0.25}
                          kind="length"
                          unitSystem={unitSystem}
                          onCommit={(v) => onModelEdit(updateSectionDimension(model, sec.id, "diameter", v))}
                        />
                      </div>
                    ) : (
                      sectionMap.get(sec.id)?.id ?? sec.id
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "loads" && (
        <div className="compact-table-wrap">
          {frameLoads.length === 0 && jointLoads.length === 0 && areaLoads.length === 0 ? (
            <div className="empty-cell">No explicit loads defined.</div>
          ) : (
            <div className="stacked-tables">
              {frameLoads.length > 0 && (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Frame Load</th>
                      <th>Frame</th>
                      <th>Type</th>
                      <th>Dir</th>
                      <th>Pos (xi)</th>
                      <th>Value</th>
                    </tr>
                  </thead>
                  <tbody>
                    {frameLoads.map((fl) => {
                      const isPoint = fl.type === "point";
                      const kind: QuantityKind = isPoint ? "force" : "force_per_length";
                      return (
                        <tr key={fl.id}>
                          <td>{fl.id}</td>
                          <td>{fl.frame_id}</td>
                          <td>{fl.type}</td>
                          <td>
                            <select
                              aria-label={`Load ${fl.id} direction`}
                              className="cell-select"
                              value={fl.direction}
                              onChange={(e) => onModelEdit(updateFrameLoadDirection(model, fl.id, e.target.value))}
                            >
                              {["V3", "V2", "P"].map((d) => (
                                <option key={d} value={d}>
                                  {d}
                                </option>
                              ))}
                            </select>
                          </td>
                          <td>
                            <input
                              type="text"
                              aria-label={`Load ${fl.id} position`}
                              className="cell-input"
                              defaultValue={(fl.relative_positions[0] ?? 0).toFixed(2)}
                              onBlur={(e) => {
                                const v = Number(e.target.value);
                                if (Number.isFinite(v)) {
                                  onModelEdit(updateFrameLoadPosition(model, fl.id, v));
                                }
                              }}
                            />
                          </td>
                          <td>
                            <div className="inline-dims">
                              <NumericCell
                                ariaLabel={`Load ${fl.id} value`}
                                siValue={fl.values[0] ?? 0}
                                kind={kind}
                                unitSystem={unitSystem}
                                onCommit={(v) => onModelEdit(updateFrameLoadValue(model, fl.id, v))}
                              />
                              <span className="unit-tag">{isPoint ? u.force : u.force_per_length}</span>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              )}

              {jointLoads.length > 0 && (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Joint Load</th>
                      <th>Joint</th>
                      <th>FX ({u.force})</th>
                      <th>FY ({u.force})</th>
                      <th>FZ ({u.force})</th>
                    </tr>
                  </thead>
                  <tbody>
                    {jointLoads.map((jl) => (
                      <tr key={jl.id}>
                        <td>{jl.id}</td>
                        <td>{jl.joint_id}</td>
                        <td>
                          <NumericCell
                            ariaLabel={`Joint load ${jl.id} FX`}
                            siValue={jl.values[0]}
                            kind="force"
                            unitSystem={unitSystem}
                            onCommit={(v) => onModelEdit(updateJointLoadComponent(model, jl.id, 0, v))}
                          />
                        </td>
                        <td>
                          <NumericCell
                            ariaLabel={`Joint load ${jl.id} FY`}
                            siValue={jl.values[1]}
                            kind="force"
                            unitSystem={unitSystem}
                            onCommit={(v) => onModelEdit(updateJointLoadComponent(model, jl.id, 1, v))}
                          />
                        </td>
                        <td>
                          <NumericCell
                            ariaLabel={`Joint load ${jl.id} FZ`}
                            siValue={jl.values[2]}
                            kind="force"
                            unitSystem={unitSystem}
                            onCommit={(v) => onModelEdit(updateJointLoadComponent(model, jl.id, 2, v))}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}

              {areaLoads.length > 0 && (
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Area Load</th>
                      <th>Area</th>
                      <th>Dir</th>
                      <th>Value ({u.force_per_area})</th>
                    </tr>
                  </thead>
                  <tbody>
                    {areaLoads.map((al) => (
                      <tr key={al.id}>
                        <td>{al.id}</td>
                        <td>{al.area_id}</td>
                        <td>{al.direction}</td>
                        <td>
                          <NumericCell
                            ariaLabel={`Area load ${al.id} value`}
                            siValue={al.value}
                            kind="force_per_area"
                            unitSystem={unitSystem}
                            onCommit={(v) => onModelEdit(updateAreaLoadValue(model, al.id, v))}
                          />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}
        </div>
      )}

      {tab === "areas" && (
        <div className="compact-table-wrap">
          <button type="button" className="btn" onClick={() => onModelEdit(addArea(model))}>+ Add Area</button>
          <table className="data-table">
            <thead><tr><th>ID</th><th>Nodes</th><th>Section</th><th>Action</th></tr></thead>
            <tbody>
              {(model.areas ?? []).map((area) => (
                <tr key={area.id}>
                  <td>{area.id}</td><td>{area.joint_ids.join(", ")}</td><td>{area.section_id}</td>
                  <td><button type="button" className="btn" onClick={() => onModelEdit(deleteArea(model, area.id))}>Delete</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "combinations" && (
        <div className="compact-table-wrap">
          <div className="subtab-actions">
            <button type="button" className="btn" onClick={() => onModelEdit(addCombination(model))}>+ Add</button>
            <button type="button" className="btn" onClick={() => onModelEdit(createLrfdCombinationPresets(model))}>LRFD Presets</button>
          </div>
          <table className="data-table">
            <thead>
              <tr>
                <th>ID</th>
                <th>Name</th>
                {(model.load_cases ?? []).map((loadCase) => (
                  <th key={loadCase.id}>{loadCase.name} Factor</th>
                ))}
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {(model.combinations ?? []).map((combo) => (
                <tr key={combo.id}>
                  <td>{combo.id}</td>
                  <td>{combo.name ?? combo.id}</td>
                  {(model.load_cases ?? []).map((loadCase) => (
                    <td key={loadCase.id}>
                      <FactorCell
                        ariaLabel={`${combo.id} ${loadCase.id} factor`}
                        value={combo.factors[loadCase.id] ?? 0}
                        onCommit={(factor) => onModelEdit(updateCombinationFactor(model, combo.id, loadCase.id, factor))}
                      />
                    </td>
                  ))}
                  <td><button type="button" className="btn" onClick={() => onModelEdit(deleteCombination(model, combo.id))}>Delete</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "design" && (
        <div className="compact-table-wrap">
          <div className="stacked-tables">
            <table className="data-table" id="design-results-table">
              <thead>
                <tr>
                  <th>Steel Member</th>
                  <th>Axial ({u.force})</th>
                  <th>Moment ({u.moment})</th>
                  <th>D/C</th>
                  <th>Status</th>
                  <th>Recommended</th>
                </tr>
              </thead>
              <tbody>
                {steelChecks.length > 0 ? (
                  steelChecks.map((c) => (
                    <tr key={c.member_id}>
                      <td>{c.member_id}</td>
                      <td>{formatQuantity(c.axial_demand, "force", unitSystem)}</td>
                      <td>{formatQuantity(c.moment_demand, "moment", unitSystem)}</td>
                      <td>{formatNumber(c.ratio)}</td>
                      <td>
                        <span
                          className={`status-chip ${
                            c.status === "PASS" ? "status-chip--pass" : "status-chip--fail"
                          }`}
                        >
                          {c.status}
                        </span>
                      </td>
                      <td>{c.recommended_section ?? "--"}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={6} className="empty-cell">
                      No steel design results yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>

            {concreteChecks.length > 0 && (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>RC Member</th>
                    <th>As,req ({u.rebar_area})</th>
                    <th>Stirrup s</th>
                    <th>Governing</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {concreteChecks.map((c) => (
                    <tr key={c.member_id}>
                      <td>{c.member_id}</td>
                      <td>{formatRebarArea(c.required_flexural_steel, unitSystem)}</td>
                      <td>
                        {c.shear_stirrups_spacing > 0
                          ? `${(c.shear_stirrups_spacing * 1000).toFixed(0)} mm`
                          : "None"}
                      </td>
                      <td>{c.biaxial_ratio.toFixed(2)}</td>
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
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

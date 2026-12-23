"use client";

import { Component, type ErrorInfo, type ReactNode, useEffect, useMemo, useRef } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { Grid, OrbitControls } from "@react-three/drei";
import * as THREE from "three";

import type { DesignCheck, MemberStations, StructuralModelPayload } from "../lib/api";
import { DEFAULT_PORTAL_MODEL } from "../lib/defaultModel";
import { memberLocalAxes, modelExtent, toThreeArray, type Vec3 } from "../lib/geometry";
import { getSectionProfile, type SectionProfile } from "../lib/sections";
import type { ForceComponent, ShellStressComponent, VizMode } from "./page";

class ViewportErrorBoundary extends Component<
  { children: ReactNode },
  { hasError: boolean; message: string }
> {
  state = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, message: error.message || "WebGL viewport unavailable." };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Handled gracefully by fallback UI so the rest of the studio remains usable.
  }

  render() {
    if (this.state.hasError) {
      return (
        <div
          style={{
            display: "flex",
            height: "100%",
            width: "100%",
            alignItems: "center",
            justifyContent: "center",
            flexDirection: "column",
            gap: "0.5rem",
            background: "#0b1220",
            color: "#94a3b8",
            padding: "2rem",
            textAlign: "center",
            fontSize: "0.9rem",
          }}
        >
          <strong style={{ color: "#e2e8f0" }}>3D WebGL viewport unavailable</strong>
          <span>{this.state.message}</span>
          <span>Analysis, AI agent, and design table remain fully active.</span>
        </div>
      );
    }
    return this.props.children;
  }
}

function toThree(pos: Vec3): THREE.Vector3 {
  const [x, y, z] = toThreeArray(pos);
  return new THREE.Vector3(x, y, z);
}

function buildSectionShape(profile: SectionProfile): THREE.Shape {
  const shape = new THREE.Shape();
  if (profile.kind === "I") {
    const hw = profile.bf / 2;
    const hd = profile.d / 2;
    const ht = profile.tw / 2;
    const tf = Math.min(profile.tf, hd * 0.45);
    shape.moveTo(-hw, -hd);
    shape.lineTo(hw, -hd);
    shape.lineTo(hw, -hd + tf);
    shape.lineTo(ht, -hd + tf);
    shape.lineTo(ht, hd - tf);
    shape.lineTo(hw, hd - tf);
    shape.lineTo(hw, hd);
    shape.lineTo(-hw, hd);
    shape.lineTo(-hw, hd - tf);
    shape.lineTo(-ht, hd - tf);
    shape.lineTo(-ht, -hd + tf);
    shape.lineTo(-hw, -hd + tf);
    shape.closePath();
    return shape;
  }
  if (profile.kind === "circle") {
    shape.absarc(0, 0, profile.D / 2, 0, Math.PI * 2, false);
    return shape;
  }
  const hb = profile.b / 2;
  const hh = profile.h / 2;
  shape.moveTo(-hb, -hh);
  shape.lineTo(hb, -hh);
  shape.lineTo(hb, hh);
  shape.lineTo(-hb, hh);
  shape.closePath();
  return shape;
}

function forceColor(ratio: number, target: THREE.Color): void {
  const t = Math.min(1, Math.max(0, ratio));
  if (t < 0.5) {
    target.lerpColors(new THREE.Color("#38bdf8"), new THREE.Color("#facc15"), t * 2);
  } else {
    target.lerpColors(new THREE.Color("#facc15"), new THREE.Color("#ef4444"), (t - 0.5) * 2);
  }
}

interface ExtrudedMemberProps {
  id: string;
  position: THREE.Vector3;
  quaternion: THREE.Quaternion;
  length: number;
  profile: SectionProfile;
  color: string;
  opacity: number;
  onSelect: (id: string) => void;
}

function ExtrudedMember({
  id,
  position,
  quaternion,
  length,
  profile,
  color,
  opacity,
  onSelect,
}: ExtrudedMemberProps) {
  const geometry = useMemo(() => {
    const shape = buildSectionShape(profile);
    return new THREE.ExtrudeGeometry(shape, { depth: length, bevelEnabled: false });
  }, [profile, length]);

  useEffect(() => {
    return () => {
      geometry.dispose();
    };
  }, [geometry]);

  return (
    <mesh
      position={position}
      quaternion={quaternion}
      geometry={geometry}
      onClick={(event) => {
        event.stopPropagation();
        onSelect(id);
      }}
    >
      <meshStandardMaterial
        color={color}
        roughness={0.35}
        metalness={0.28}
        transparent={opacity < 1}
        opacity={opacity}
      />
    </mesh>
  );
}

function AreasLayer({
  model,
  selected,
  stresses,
  stressComponent,
  showStressContours,
  onSelect,
}: {
  model: StructuralModelPayload;
  selected: string;
  stresses: Record<string, Record<string, number>> | null;
  stressComponent: ShellStressComponent;
  showStressContours: boolean;
  onSelect: (id: string) => void;
}) {
  const areas = useMemo(() => {
    const areaModels = model.areas ?? [];
    const jointMap = new Map(model.joints.map((joint) => [joint.id, toThree(joint.position)]));
    const maxStress = Math.max(
      0,
      ...Object.values(stresses ?? {}).map((stress) => Math.abs(stress[stressComponent] ?? 0)),
    );
    const rendered: Array<{ id: string; meshGeo: THREE.BufferGeometry; edgeGeo: THREE.BufferGeometry }> = [];

    for (const area of areaModels) {
      if (area.joint_ids.length < 3 || !area.joint_ids.every((id) => jointMap.has(id))) continue;
      const points = area.joint_ids.map((id) => jointMap.get(id)!);
      const triangles = points.length === 4 ? [[0, 1, 2], [0, 2, 3]] : [[0, 1, 2]];
      const vertices: number[] = [];
      const colors: number[] = [];
      for (const triangle of triangles) {
        for (const pointIndex of triangle) {
          const point = points[pointIndex];
          vertices.push(point.x, point.y, point.z);
        }
        if (showStressContours) {
          const stress = Math.abs(stresses?.[area.id]?.[stressComponent] ?? 0);
          const color = new THREE.Color();
          forceColor(maxStress > 0 ? stress / maxStress : 0, color);
          for (let index = 0; index < 3; index += 1) colors.push(color.r, color.g, color.b);
        }
      }

      const meshGeo = new THREE.BufferGeometry();
      meshGeo.setAttribute("position", new THREE.Float32BufferAttribute(vertices, 3));
      if (showStressContours) meshGeo.setAttribute("color", new THREE.Float32BufferAttribute(colors, 3));
      meshGeo.computeVertexNormals();

      const edgeVertices: number[] = [];
      for (let index = 0; index < points.length; index += 1) {
        const from = points[index];
        const to = points[(index + 1) % points.length];
        edgeVertices.push(from.x, from.y, from.z, to.x, to.y, to.z);
      }
      const edgeGeo = new THREE.BufferGeometry();
      edgeGeo.setAttribute("position", new THREE.Float32BufferAttribute(edgeVertices, 3));
      rendered.push({ id: area.id, meshGeo, edgeGeo });
    }
    return rendered;
  }, [model, showStressContours, stressComponent, stresses]);

  useEffect(() => {
    return () => {
      for (const area of areas) {
        area.meshGeo.dispose();
        area.edgeGeo.dispose();
      }
    };
  }, [areas]);

  return (
    <group>
      {areas.map((area) => (
        <group key={area.id}>
          <mesh
            geometry={area.meshGeo}
            onClick={(event) => {
              event.stopPropagation();
              onSelect(area.id);
            }}
          >
            <meshStandardMaterial
              color={showStressContours ? "#ffffff" : "#a78bfa"}
              vertexColors={showStressContours}
              transparent={!showStressContours}
              opacity={showStressContours ? 0.88 : 0.32}
              side={THREE.DoubleSide}
            />
          </mesh>
          <lineSegments geometry={area.edgeGeo}>
            <lineBasicMaterial color={selected === area.id ? "#f59e0b" : "#c4b5fd"} />
          </lineSegments>
        </group>
      ))}
    </group>
  );
}

interface DeformedOverlayProps {
  model: StructuralModelPayload;
  jointDisps: Record<string, number[]> | null;
  memberDisps: Record<string, [number, number, number][]> | null;
  scaleFactor: number;
  animate: boolean;
  color: string;
}

function DeformedOverlay({
  model,
  jointDisps,
  memberDisps,
  scaleFactor,
  animate,
  color,
}: DeformedOverlayProps) {
  const data = useMemo(() => {
    const jMap = new Map(model.joints.map((j) => [j.id, j.position]));
    const baseCoords: number[] = [];
    const dispCoords: number[] = [];

    for (const frame of model.frames) {
      const pi = jMap.get(frame.joint_i_id);
      const pj = jMap.get(frame.joint_j_id);
      if (!pi || !pj) continue;
      const mDisp = memberDisps?.[frame.id];
      if (mDisp && mDisp.length >= 2) {
        const n = mDisp.length;
        for (let k = 0; k < n - 1; k += 1) {
          const xi0 = k / (n - 1);
          const xi1 = (k + 1) / (n - 1);
          const b0: Vec3 = [
            pi[0] + xi0 * (pj[0] - pi[0]),
            pi[1] + xi0 * (pj[1] - pi[1]),
            pi[2] + xi0 * (pj[2] - pi[2]),
          ];
          const b1: Vec3 = [
            pi[0] + xi1 * (pj[0] - pi[0]),
            pi[1] + xi1 * (pj[1] - pi[1]),
            pi[2] + xi1 * (pj[2] - pi[2]),
          ];
          const bt0 = toThreeArray(b0);
          const bt1 = toThreeArray(b1);
          const dt0 = toThreeArray(mDisp[k]);
          const dt1 = toThreeArray(mDisp[k + 1]);
          baseCoords.push(...bt0, ...bt1);
          dispCoords.push(...dt0, ...dt1);
        }
      } else {
        const di = jointDisps?.[frame.joint_i_id] ?? [0, 0, 0];
        const dj = jointDisps?.[frame.joint_j_id] ?? [0, 0, 0];
        baseCoords.push(...toThreeArray(pi), ...toThreeArray(pj));
        dispCoords.push(
          ...toThreeArray([di[0] ?? 0, di[1] ?? 0, di[2] ?? 0]),
          ...toThreeArray([dj[0] ?? 0, dj[1] ?? 0, dj[2] ?? 0]),
        );
      }
    }

    const baseArr = new Float32Array(baseCoords);
    const dispArr = new Float32Array(dispCoords);
    const liveArr = new Float32Array(baseCoords.length);
    for (let i = 0; i < baseCoords.length; i += 1) {
      liveArr[i] = baseArr[i] + dispArr[i] * scaleFactor;
    }

    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(liveArr, 3));
    return { geo, baseArr, dispArr, liveArr };
  }, [model, jointDisps, memberDisps, scaleFactor]);

  const timeRef = useRef(0);

  useEffect(() => {
    return () => {
      data.geo.dispose();
    };
  }, [data.geo]);

  useFrame((_, delta) => {
    let phase = 1;
    if (animate) {
      timeRef.current += delta;
      phase = Math.sin(2 * Math.PI * 0.8 * timeRef.current);
    }
    const { baseArr, dispArr, liveArr, geo } = data;
    for (let i = 0; i < baseArr.length; i += 1) {
      liveArr[i] = baseArr[i] + dispArr[i] * scaleFactor * phase;
    }
    const attr = geo.getAttribute("position") as THREE.BufferAttribute;
    attr.needsUpdate = true;
  });

  if (!data.baseArr.length) return null;

  return (
    <lineSegments geometry={data.geo}>
      <lineBasicMaterial color={color} linewidth={2} />
    </lineSegments>
  );
}

function ForceDiagramsLayer({
  model,
  stations,
  component,
  extent,
}: {
  model: StructuralModelPayload;
  stations: Record<string, MemberStations>;
  component: ForceComponent;
  extent: number;
}) {
  const { lineGeo, fillGeo } = useMemo(() => {
    const jMap = new Map(model.joints.map((j) => [j.id, j.position]));
    let maxAbs = 0;
    for (const st of Object.values(stations)) {
      const arrs =
        component === "BMD"
          ? [st.M2, st.M3]
          : component === "SFD"
            ? [st.V2, st.V3]
            : [st.P];
      for (const arr of arrs) {
        for (const v of arr) {
          if (Math.abs(v) > maxAbs) maxAbs = Math.abs(v);
        }
      }
    }
    if (maxAbs < 1e-12) return { lineGeo: null, fillGeo: null };
    const diagScale = (0.12 * extent) / maxAbs;

    const linePos: number[] = [];
    const lineCol: number[] = [];
    const fillPos: number[] = [];
    const fillCol: number[] = [];
    const col = new THREE.Color();

    for (const frame of model.frames) {
      const st = stations[frame.id];
      const pi = jMap.get(frame.joint_i_id);
      const pj = jMap.get(frame.joint_j_id);
      if (!st || !pi || !pj || st.xi.length < 2) continue;
      const axes = memberLocalAxes(pi, pj);

      const series: { vals: number[]; dir: Vec3 }[] =
        component === "BMD"
          ? [
              { vals: st.M2, dir: axes.e3 },
              { vals: st.M3, dir: axes.e2 },
            ]
          : component === "SFD"
            ? [
                { vals: st.V3, dir: axes.e3 },
                { vals: st.V2, dir: axes.e2 },
              ]
            : [{ vals: st.P, dir: axes.e3 }];

      for (const { vals, dir } of series) {
        const sMax = Math.max(...vals.map((v) => Math.abs(v)), 0);
        if (sMax < 1e-9 * maxAbs) continue;
        const dirT = toThree(dir);

        for (let k = 0; k < st.xi.length; k += 1) {
          const xi = st.xi[k];
          const v = vals[k] ?? 0;
          const base = toThree([
            pi[0] + xi * (pj[0] - pi[0]),
            pi[1] + xi * (pj[1] - pi[1]),
            pi[2] + xi * (pj[2] - pi[2]),
          ]);
          const tip = base.clone().addScaledVector(dirT, v * diagScale);
          forceColor(Math.abs(v) / maxAbs, col);

          // Hatch line
          linePos.push(base.x, base.y, base.z, tip.x, tip.y, tip.z);
          lineCol.push(col.r, col.g, col.b, col.r, col.g, col.b);

          if (k < st.xi.length - 1) {
            const xiN = st.xi[k + 1];
            const vN = vals[k + 1] ?? 0;
            const baseN = toThree([
              pi[0] + xiN * (pj[0] - pi[0]),
              pi[1] + xiN * (pj[1] - pi[1]),
              pi[2] + xiN * (pj[2] - pi[2]),
            ]);
            const tipN = baseN.clone().addScaledVector(dirT, vN * diagScale);
            const colN = new THREE.Color();
            forceColor(Math.abs(vN) / maxAbs, colN);

            // Outline segment
            linePos.push(tip.x, tip.y, tip.z, tipN.x, tipN.y, tipN.z);
            lineCol.push(col.r, col.g, col.b, colN.r, colN.g, colN.b);

            // Filled quad (2 triangles)
            fillPos.push(
              base.x, base.y, base.z,
              tip.x, tip.y, tip.z,
              tipN.x, tipN.y, tipN.z,
              base.x, base.y, base.z,
              tipN.x, tipN.y, tipN.z,
              baseN.x, baseN.y, baseN.z,
            );
            fillCol.push(
              col.r, col.g, col.b,
              col.r, col.g, col.b,
              colN.r, colN.g, colN.b,
              col.r, col.g, col.b,
              colN.r, colN.g, colN.b,
              colN.r, colN.g, colN.b,
            );
          }
        }
      }
    }

    if (!linePos.length) return { lineGeo: null, fillGeo: null };
    const lg = new THREE.BufferGeometry();
    lg.setAttribute("position", new THREE.Float32BufferAttribute(linePos, 3));
    lg.setAttribute("color", new THREE.Float32BufferAttribute(lineCol, 3));

    const fg = new THREE.BufferGeometry();
    fg.setAttribute("position", new THREE.Float32BufferAttribute(fillPos, 3));
    fg.setAttribute("color", new THREE.Float32BufferAttribute(fillCol, 3));
    return { lineGeo: lg, fillGeo: fg };
  }, [model, stations, component, extent]);

  useEffect(() => {
    return () => {
      lineGeo?.dispose();
      fillGeo?.dispose();
    };
  }, [lineGeo, fillGeo]);

  if (!lineGeo || !fillGeo) return null;

  return (
    <group>
      <mesh geometry={fillGeo}>
        <meshBasicMaterial vertexColors transparent opacity={0.35} side={THREE.DoubleSide} />
      </mesh>
      <lineSegments geometry={lineGeo}>
        <lineBasicMaterial vertexColors />
      </lineSegments>
    </group>
  );
}

function LoadArrowsLayer({
  model,
  extent,
}: {
  model: StructuralModelPayload;
  extent: number;
}) {
  const arrows = useMemo(() => {
    const out: THREE.ArrowHelper[] = [];
    const jMap = new Map(model.joints.map((j) => [j.id, j.position]));
    const fMap = new Map(model.frames.map((f) => [f.id, f]));
    const baseLen = 0.08 * extent;

    const fls = model.frame_loads ?? [];
    const maxDist = Math.max(...fls.filter((l) => l.type === "distributed").map((l) => Math.abs(l.values[0] ?? 0)), 1);
    const maxPt = Math.max(...fls.filter((l) => l.type === "point").map((l) => Math.abs(l.values[0] ?? 0)), 1);

    for (const fl of fls) {
      const val = fl.values[0] ?? 0;
      if (Math.abs(val) < 1e-6 || !["P", "V2", "V3"].includes(fl.direction)) continue;
      const frame = fMap.get(fl.frame_id);
      if (!frame) continue;
      const pi = jMap.get(frame.joint_i_id);
      const pj = jMap.get(frame.joint_j_id);
      if (!pi || !pj) continue;
      const axes = memberLocalAxes(pi, pj);
      const rawDir = fl.direction === "P" ? axes.e1 : fl.direction === "V2" ? axes.e2 : axes.e3;
      const sign = val >= 0 ? 1 : -1;
      const dirThree = toThree([rawDir[0] * sign, rawDir[1] * sign, rawDir[2] * sign]).normalize();

      if (fl.type === "distributed") {
        const len = baseLen * Math.max(0.4, Math.abs(val) / maxDist);
        for (let k = 0; k < 5; k += 1) {
          const xi = k / 4;
          const target = toThree([
            pi[0] + xi * (pj[0] - pi[0]),
            pi[1] + xi * (pj[1] - pi[1]),
            pi[2] + xi * (pj[2] - pi[2]),
          ]);
          const origin = target.clone().addScaledVector(dirThree, -len);
          out.push(new THREE.ArrowHelper(dirThree, origin, len, 0xf472b6, len * 0.25, len * 0.14));
        }
      } else if (fl.type === "point") {
        const xi = Math.min(1, Math.max(0, fl.relative_positions[0] ?? 0.5));
        const len = baseLen * 1.2 * Math.max(0.4, Math.abs(val) / maxPt);
        const target = toThree([
          pi[0] + xi * (pj[0] - pi[0]),
          pi[1] + xi * (pj[1] - pi[1]),
          pi[2] + xi * (pj[2] - pi[2]),
        ]);
        const origin = target.clone().addScaledVector(dirThree, -len);
        out.push(new THREE.ArrowHelper(dirThree, origin, len, 0xfb923c, len * 0.25, len * 0.15));
      }
    }

    const jls = model.joint_loads ?? [];
    const maxJl = Math.max(
      ...jls.map((l) => Math.hypot(l.values[0], l.values[1], l.values[2])),
      1,
    );
    for (const jl of jls) {
      const fMag = Math.hypot(jl.values[0], jl.values[1], jl.values[2]);
      if (fMag < 1e-6) continue;
      const jp = jMap.get(jl.joint_id);
      if (!jp) continue;
      const dirThree = toThree([jl.values[0], jl.values[1], jl.values[2]]).normalize();
      const len = baseLen * 1.15 * Math.max(0.4, fMag / maxJl);
      const target = toThree(jp);
      const origin = target.clone().addScaledVector(dirThree, -len);
      out.push(new THREE.ArrowHelper(dirThree, origin, len, 0xfacc15, len * 0.25, len * 0.15));
    }

    const als = model.area_loads ?? [];
    const maxAl = Math.max(...als.map((l) => Math.abs(l.value)), 1);
    const aMap = new Map((model.areas ?? []).map((a) => [a.id, a]));
    for (const al of als) {
      if (Math.abs(al.value) < 1e-6 || al.direction !== "FZ") continue;
      const area = aMap.get(al.area_id);
      if (!area) continue;
      const pts = area.joint_ids.map((id) => jMap.get(id)).filter((p): p is Vec3 => Boolean(p));
      if (!pts.length) continue;
      const c: Vec3 = [
        pts.reduce((s, p) => s + p[0], 0) / pts.length,
        pts.reduce((s, p) => s + p[1], 0) / pts.length,
        pts.reduce((s, p) => s + p[2], 0) / pts.length,
      ];
      const sign = al.value >= 0 ? 1 : -1;
      const dirThree = toThree([0, 0, sign]).normalize();
      const len = baseLen * Math.max(0.4, Math.abs(al.value) / maxAl);
      const target = toThree(c);
      const origin = target.clone().addScaledVector(dirThree, -len);
      out.push(new THREE.ArrowHelper(dirThree, origin, len, 0xc084fc, len * 0.25, len * 0.15));
    }

    return out;
  }, [model, extent]);

  useEffect(() => {
    return () => {
      for (const a of arrows) {
        a.line.geometry.dispose();
        (a.line.material as THREE.Material).dispose();
        a.cone.geometry.dispose();
        (a.cone.material as THREE.Material).dispose();
      }
    };
  }, [arrows]);

  return (
    <group>
      {arrows.map((arrow, idx) => (
        <primitive key={idx} object={arrow} />
      ))}
    </group>
  );
}

export interface StructuralViewportProps {
  model: StructuralModelPayload | null;
  selected: string;
  designChecks: Record<string, DesignCheck>;
  vizMode?: VizMode;
  showLoads?: boolean;
  animate?: boolean;
  forceComponent?: ForceComponent;
  displacements?: Record<string, number[]> | null;
  memberDisplacements?: Record<string, [number, number, number][]> | null;
  modeShape?: Record<string, number[]> | null;
  memberModeShape?: Record<string, [number, number, number][]> | null;
  memberStations?: Record<string, MemberStations> | null;
  areaStresses?: Record<string, Record<string, number>> | null;
  areaStressComponent?: ShellStressComponent;
  showStressContours?: boolean;
  deformationScale?: number;
  onSelect: (id: string) => void;
}

export default function StructuralViewport({
  model,
  selected,
  designChecks,
  vizMode = "model",
  showLoads = true,
  animate = true,
  forceComponent = "BMD",
  displacements = null,
  memberDisplacements = null,
  modeShape = null,
  memberModeShape = null,
  memberStations = null,
  areaStresses = null,
  areaStressComponent = "von_mises_top",
  showStressContours = false,
  deformationScale = 1.0,
  onSelect,
}: StructuralViewportProps) {
  const activeModel = model ?? DEFAULT_PORTAL_MODEL;
  const extent = useMemo(() => modelExtent(activeModel), [activeModel]);

  const { joints, members, center } = useMemo(() => {
    const jointMap = new Map<string, Vec3>();
    const xs: number[] = [];
    const ys: number[] = [];
    const zs: number[] = [];

    const renderedJoints = activeModel.joints.map((joint) => {
      jointMap.set(joint.id, joint.position);
      const t = toThreeArray(joint.position);
      xs.push(t[0]);
      ys.push(t[1]);
      zs.push(t[2]);
      return {
        id: joint.id,
        position: t,
        isRestrained: Boolean(joint.restraint_id),
      };
    });

    const cx = xs.length ? (Math.min(...xs) + Math.max(...xs)) / 2 : 0;
    const cy = ys.length ? (Math.min(...ys) + Math.max(...ys)) / 2 : 1.5;
    const cz = zs.length ? (Math.min(...zs) + Math.max(...zs)) / 2 : 0;

    const secMap = new Map(activeModel.frame_sections.map((s) => [s.id, s]));

    const renderedMembers = activeModel.frames
      .map((frame) => {
        const pi = jointMap.get(frame.joint_i_id);
        const pj = jointMap.get(frame.joint_j_id);
        if (!pi || !pj) return null;
        const axes = memberLocalAxes(pi, pj);
        if (axes.length <= 1e-6) return null;

        const basis = new THREE.Matrix4().makeBasis(
          toThree(axes.e2),
          toThree(axes.e3),
          toThree(axes.e1),
        );
        const quaternion = new THREE.Quaternion().setFromRotationMatrix(basis);

        let color = "#38bdf8";
        if (frame.id === selected) {
          color = "#f59e0b";
        } else if (designChecks[frame.id]) {
          color = designChecks[frame.id].status === "PASS" ? "#34d399" : "#fb7185";
        }

        return {
          id: frame.id,
          position: toThree(pi),
          quaternion,
          length: axes.length,
          profile: getSectionProfile(secMap.get(frame.section_id)),
          color,
        };
      })
      .filter((item): item is NonNullable<typeof item> => item !== null);

    return {
      joints: renderedJoints,
      members: renderedMembers,
      center: [cx, cy, cz] as [number, number, number],
    };
  }, [activeModel, selected, designChecks]);

  const deformedScaleFactor = useMemo(() => {
    let maxD = 0;
    if (displacements) {
      for (const d of Object.values(displacements)) {
        const m = Math.hypot(d[0] ?? 0, d[1] ?? 0, d[2] ?? 0);
        if (m > maxD) maxD = m;
      }
    }
    if (maxD <= 1e-12) return 1;
    return ((0.08 * extent) / maxD) * deformationScale;
  }, [displacements, extent, deformationScale]);

  const modeScaleFactor = useMemo(() => {
    let maxM = 0;
    if (modeShape) {
      for (const d of Object.values(modeShape)) {
        const m = Math.hypot(d[0] ?? 0, d[1] ?? 0, d[2] ?? 0);
        if (m > maxM) maxM = m;
      }
    }
    if (maxM <= 1e-12) return 1;
    return ((0.15 * extent) / maxM) * deformationScale;
  }, [modeShape, extent, deformationScale]);

  const memberOpacity = vizMode === "model" ? 1 : 0.25;
  const gridSize = Math.max(24, Math.ceil(extent * 2.5));

  return (
    <ViewportErrorBoundary>
      <Canvas
        camera={{
          position: [center[0] + extent * 0.95, center[1] + extent * 0.65, center[2] + extent * 1.1],
          fov: 46,
        }}
      >
        <color attach="background" args={["#0b1220"]} />
        <ambientLight intensity={1.15} />
        <directionalLight position={[10, 14, 8]} intensity={1.35} />
        <Grid
          args={[gridSize, gridSize]}
          position={[center[0], -0.01, center[2]]}
          cellColor="#1e293b"
          sectionColor="#334155"
          fadeDistance={gridSize * 1.5}
        />

        <AreasLayer
          model={activeModel}
          selected={selected}
          stresses={areaStresses}
          stressComponent={areaStressComponent}
          showStressContours={showStressContours}
          onSelect={onSelect}
        />

        {joints.map((joint) => (
          <group key={joint.id} position={joint.position}>
            <mesh>
              <sphereGeometry args={[0.085, 14, 14]} />
              <meshStandardMaterial color="#e2e8f0" roughness={0.35} />
            </mesh>
            {joint.isRestrained && (
              <mesh position={[0, -0.18, 0]}>
                <coneGeometry args={[0.24, 0.28, 4]} />
                <meshStandardMaterial color="#64748b" roughness={0.5} metalness={0.2} />
              </mesh>
            )}
          </group>
        ))}

        {members.map((member) => (
          <ExtrudedMember
            key={member.id}
            id={member.id}
            position={member.position}
            quaternion={member.quaternion}
            length={member.length}
            profile={member.profile}
            color={member.color}
            opacity={memberOpacity}
            onSelect={onSelect}
          />
        ))}

        {vizMode === "deformed" && (displacements || memberDisplacements) && (
          <DeformedOverlay
            model={activeModel}
            jointDisps={displacements}
            memberDisps={memberDisplacements}
            scaleFactor={deformedScaleFactor}
            animate={animate}
            color="#38bdf8"
          />
        )}

        {vizMode === "mode" && (modeShape || memberModeShape) && (
          <DeformedOverlay
            model={activeModel}
            jointDisps={modeShape}
            memberDisps={memberModeShape}
            scaleFactor={modeScaleFactor}
            animate={animate}
            color="#facc15"
          />
        )}

        {vizMode === "forces" && memberStations && (
          <ForceDiagramsLayer
            model={activeModel}
            stations={memberStations}
            component={forceComponent}
            extent={extent}
          />
        )}

        {showLoads && <LoadArrowsLayer model={activeModel} extent={extent} />}

        <OrbitControls makeDefault target={center} />
      </Canvas>
    </ViewportErrorBoundary>
  );
}

"use client";

import { Component, type ErrorInfo, type ReactNode, useMemo } from "react";
import { Canvas } from "@react-three/fiber";
import { Grid, OrbitControls } from "@react-three/drei";
import * as THREE from "three";

import type { DesignCheck, StructuralModelPayload } from "../lib/api";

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

interface RenderedMember {
  id: string;
  midpoint: [number, number, number];
  length: number;
  quaternion: THREE.Quaternion;
  color: string;
}

interface RenderedJoint {
  id: string;
  position: [number, number, number];
  isRestrained: boolean;
}

// Map structural Z-up coordinates [x, y, z] to Three.js Y-up coordinates [x, z, -y]
function toThreeCoords(pos: [number, number, number]): THREE.Vector3 {
  return new THREE.Vector3(pos[0], pos[2], -pos[1]);
}

const DEFAULT_MODEL: StructuralModelPayload = {
  name: "Default Portal Frame",
  units: "SI",
  restraints: [{ id: "FIX", fixed: [true, true, true, true, true, true] }],
  frame_sections: [{ kind: "w_shape", id: "W12X40", material_id: "STEEL", designation: "W12X40" }],
  joints: [
    { id: "J1", position: [-3, 0, 0], restraint_id: "FIX" },
    { id: "J2", position: [3, 0, 0], restraint_id: "FIX" },
    { id: "J3", position: [-3, 0, 3.5] },
    { id: "J4", position: [3, 0, 3.5] },
  ],
  frames: [
    { id: "C1", joint_i_id: "J1", joint_j_id: "J3", section_id: "W12X40" },
    { id: "C2", joint_i_id: "J2", joint_j_id: "J4", section_id: "W12X40" },
    { id: "B1", joint_i_id: "J3", joint_j_id: "J4", section_id: "W12X40" },
  ],
};

export default function StructuralViewport({
  model,
  selected,
  designChecks,
  onSelect,
}: {
  model: StructuralModelPayload | null;
  selected: string;
  designChecks: Record<string, DesignCheck>;
  onSelect: (id: string) => void;
}) {
  const activeModel = model ?? DEFAULT_MODEL;

  const { joints, members, center } = useMemo(() => {
    const up = new THREE.Vector3(0, 1, 0);
    const jointMap = new Map<string, THREE.Vector3>();
    const xs: number[] = [];
    const ys: number[] = [];
    const zs: number[] = [];

    const renderedJoints: RenderedJoint[] = activeModel.joints.map((joint) => {
      const vec = toThreeCoords(joint.position);
      jointMap.set(joint.id, vec);
      xs.push(vec.x);
      ys.push(vec.y);
      zs.push(vec.z);
      return {
        id: joint.id,
        position: [vec.x, vec.y, vec.z],
        isRestrained: Boolean(joint.restraint_id),
      };
    });

    const cx = xs.length ? (Math.min(...xs) + Math.max(...xs)) / 2 : 0;
    const cy = ys.length ? (Math.min(...ys) + Math.max(...ys)) / 2 : 1.5;
    const cz = zs.length ? (Math.min(...zs) + Math.max(...zs)) / 2 : 0;

    const renderedMembers: RenderedMember[] = activeModel.frames
      .map((frame) => {
        const start = jointMap.get(frame.joint_i_id);
        const end = jointMap.get(frame.joint_j_id);
        if (!start || !end) return null;

        const dir = new THREE.Vector3().subVectors(end, start);
        const length = dir.length();
        if (length <= 1e-6) return null;

        const midpoint = new THREE.Vector3().addVectors(start, end).multiplyScalar(0.5);
        const quat = new THREE.Quaternion().setFromUnitVectors(up, dir.clone().normalize());

        let color = "#38bdf8";
        if (frame.id === selected) {
          color = "#f59e0b";
        } else if (designChecks[frame.id]) {
          color = designChecks[frame.id].status === "PASS" ? "#34d399" : "#fb7185";
        }

        return {
          id: frame.id,
          midpoint: [midpoint.x, midpoint.y, midpoint.z],
          length,
          quaternion: quat,
          color,
        };
      })
      .filter((item): item is RenderedMember => item !== null);

    return {
      joints: renderedJoints,
      members: renderedMembers,
      center: [cx, cy, cz] as [number, number, number],
    };
  }, [activeModel, selected, designChecks]);

  return (
    <ViewportErrorBoundary>
      <Canvas camera={{ position: [center[0] + 7, center[1] + 4.5, center[2] + 8], fov: 46 }}>
        <color attach="background" args={["#0b1220"]} />
        <ambientLight intensity={1.1} />
        <directionalLight position={[8, 12, 6]} intensity={1.3} />
        <Grid
          args={[28, 28]}
          position={[center[0], -0.01, center[2]]}
          cellColor="#1e293b"
          sectionColor="#334155"
          fadeDistance={36}
        />
        {joints.map((joint) => (
          <group key={joint.id} position={joint.position}>
            <mesh>
              <sphereGeometry args={[0.095, 16, 16]} />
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
          <mesh
            key={member.id}
            position={member.midpoint}
            quaternion={member.quaternion}
            onClick={(event) => {
              event.stopPropagation();
              onSelect(member.id);
            }}
          >
            <boxGeometry args={[0.16, member.length, 0.2]} />
            <meshStandardMaterial color={member.color} roughness={0.32} metalness={0.28} />
          </mesh>
        ))}
        <OrbitControls makeDefault target={center} />
      </Canvas>
    </ViewportErrorBoundary>
  );
}

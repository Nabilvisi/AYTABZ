"use client";

import { Canvas } from "@react-three/fiber";
import { Grid, OrbitControls } from "@react-three/drei";

export default function StructuralViewport({
  selected,
  onSelect,
}: {
  selected: string;
  onSelect: (id: string) => void;
}) {
  const joints: [number, number, number][] = [
    [-2, 0, 0],
    [2, 0, 0],
    [-2, 3, 0],
    [2, 3, 0],
  ];
  const members: [string, [number, number, number], [number, number, number]][] = [
    ["F1", joints[0], joints[2]],
    ["F2", joints[1], joints[3]],
    ["F3", joints[2], joints[3]],
    ["F4", joints[0], joints[1]],
  ];

  return (
    <Canvas camera={{ position: [7, 7, 7], fov: 50 }}>
      <color attach="background" args={["#0f172a"]} />
      <ambientLight intensity={1.5} />
      <directionalLight position={[5, 8, 5]} />
      <Grid args={[20, 20]} position={[0, -0.01, 0]} cellColor="#334155" sectionColor="#475569" />
      {joints.map((joint, index) => (
        <mesh key={index} position={joint}>
          <sphereGeometry args={[0.09, 16, 16]} />
          <meshStandardMaterial color="#a3e635" />
        </mesh>
      ))}
      {members.map(([id, start, end]) => {
        const midpoint: [number, number, number] = [
          (start[0] + end[0]) / 2,
          (start[1] + end[1]) / 2,
          (start[2] + end[2]) / 2,
        ];
        const length = Math.sqrt(
          (end[0] - start[0]) ** 2 +
          (end[1] - start[1]) ** 2 +
          (end[2] - start[2]) ** 2,
        );
        return (
          <mesh key={id} position={midpoint} onClick={() => onSelect(id)}>
            <boxGeometry args={[0.12, length, 0.12]} />
            <meshStandardMaterial color={selected === id ? "#f59e0b" : "#38bdf8"} />
          </mesh>
        );
      })}
      <OrbitControls makeDefault />
    </Canvas>
  );
}

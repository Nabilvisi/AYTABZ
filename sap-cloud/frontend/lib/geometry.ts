import type { StructuralModelPayload } from "./api";

export type Vec3 = [number, number, number];

export interface LocalAxes {
  e1: Vec3;
  e2: Vec3;
  e3: Vec3;
  length: number;
}

function cross(a: Vec3, b: Vec3): Vec3 {
  return [
    a[1] * b[2] - a[2] * b[1],
    a[2] * b[0] - a[0] * b[2],
    a[0] * b[1] - a[1] * b[0],
  ];
}

function norm(v: Vec3): number {
  return Math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
}

function scale(v: Vec3, s: number): Vec3 {
  return [v[0] * s, v[1] * s, v[2] * s];
}

/**
 * Mirrors backend fea_kernel.frame_rotation_matrix exactly (structural Z-up coordinates).
 */
export function memberLocalAxes(pi: Vec3, pj: Vec3): LocalAxes {
  const dx: Vec3 = [pj[0] - pi[0], pj[1] - pi[1], pj[2] - pi[2]];
  const length = norm(dx);
  if (length <= 1e-12) {
    return {
      e1: [1, 0, 0],
      e2: [0, 1, 0],
      e3: [0, 0, 1],
      length: 0,
    };
  }
  const e1 = scale(dx, 1 / length);
  const zAxis: Vec3 = [0, 0, 1];
  const c = cross(zAxis, e1);
  const nc = norm(c);
  const e2: Vec3 = nc > 1e-8 ? scale(c, 1 / nc) : [0, 1, 0];
  const e3 = cross(e1, e2);
  return { e1, e2, e3, length };
}

/** Map structural Z-up [x, y, z] to Three.js Y-up [x, z, -y]. */
export function toThreeArray(pos: Vec3): Vec3 {
  return [pos[0], pos[2], -pos[1]];
}

export function modelExtent(model: StructuralModelPayload): number {
  if (!model.joints.length) return 6;
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  let minZ = Infinity;
  let maxZ = -Infinity;
  for (const j of model.joints) {
    const [x, y, z] = j.position;
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (y < minY) minY = y;
    if (y > maxY) maxY = y;
    if (z < minZ) minZ = z;
    if (z > maxZ) maxZ = z;
  }
  const dx = maxX - minX;
  const dy = maxY - minY;
  const dz = maxZ - minZ;
  const diag = Math.sqrt(dx * dx + dy * dy + dz * dz);
  return diag > 1e-6 ? diag : 6;
}

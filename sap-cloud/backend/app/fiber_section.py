from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

import numpy as np

from .fea_kernel import W_SHAPE_CATALOG, utc_timestamp_now


@dataclass(frozen=True)
class Fiber:
    y: float
    area: float
    material: str  # "steel" | "concrete"


def _steel_stress_tangent(eps: float, es: float, fy: float, b: float = 0.005) -> tuple[float, float]:
    eps_y = fy / es
    if abs(eps) <= eps_y:
        return es * eps, es
    sign = 1.0 if eps >= 0.0 else -1.0
    sigma = sign * (fy + b * es * (abs(eps) - eps_y))
    return sigma, b * es


def _concrete_stress_tangent(eps: float, fc: float, eps_c0: float = 0.002, eps_cu: float = 0.0038) -> tuple[float, float]:
    """Hognestad parabola in compression (eps < 0), zero tension."""
    if eps >= 0.0:
        return 0.0, 0.0
    ec = -eps
    if ec > eps_cu:
        return 0.0, 1e-6
    if ec <= eps_c0:
        r = ec / eps_c0
        sigma = -fc * (2.0 * r - r * r)
        e_tan = (2.0 * fc / eps_c0) * (1.0 - r)
        return sigma, max(e_tan, 1.0)
    # Linear post-peak descending branch to 0.85*fc at eps_cu
    slope = -0.15 * fc / max(eps_cu - eps_c0, 1e-6)
    sigma = -(fc + slope * (ec - eps_c0))
    return sigma, max(abs(slope), 1.0)


def build_rectangular_steel_fibers(width: float, height: float, n_layers: int = 40) -> list[Fiber]:
    dy = height / n_layers
    da = width * dy
    return [
        Fiber(y=-0.5 * height + (i + 0.5) * dy, area=da, material="steel")
        for i in range(n_layers)
    ]


def build_w_shape_fibers(designation: str, n_flange: int = 8, n_web: int = 24) -> list[Fiber]:
    sec = W_SHAPE_CATALOG.get(designation.upper())
    if sec is None:
        raise ValueError(f"Unknown W-shape '{designation}'.")
    d = float(sec["depth"])
    bf = float(sec.get("bf", d * 0.72))
    tf = float(sec.get("tf", d * 0.05))
    tw = float(sec.get("tw", d * 0.03))
    hw = max(1e-4, d - 2.0 * tf)

    fibers: list[Fiber] = []
    dy_f = tf / n_flange
    da_f = bf * dy_f
    for i in range(n_flange):
        fibers.append(Fiber(y=-0.5 * d + (i + 0.5) * dy_f, area=da_f, material="steel"))
        fibers.append(Fiber(y=0.5 * d - (i + 0.5) * dy_f, area=da_f, material="steel"))

    dy_w = hw / n_web
    da_w = tw * dy_w
    for i in range(n_web):
        fibers.append(Fiber(y=-0.5 * hw + (i + 0.5) * dy_w, area=da_w, material="steel"))
    return fibers


def build_rc_beam_fibers(
    width: float,
    height: float,
    as_bot_m2: float,
    d_bot_m: float,
    as_top_m2: float = 0.0,
    d_top_m: float = 0.05,
    n_layers: int = 40,
) -> list[Fiber]:
    dy = height / n_layers
    da = width * dy
    fibers = [
        Fiber(y=-0.5 * height + (i + 0.5) * dy, area=da, material="concrete")
        for i in range(n_layers)
    ]
    # Note: positive curvature puts top (y > 0) in compression (eps < 0) and bottom (y < 0) in tension (eps > 0)
    y_bot = 0.5 * height - d_bot_m
    fibers.append(Fiber(y=y_bot, area=as_bot_m2, material="steel"))
    if as_top_m2 > 0.0:
        y_top = 0.5 * height - d_top_m
        fibers.append(Fiber(y=y_top, area=as_top_m2, material="steel"))
    return fibers


def fiber_moment_curvature(
    fibers: list[Fiber],
    *,
    axial_load_n: float = 0.0,
    max_curvature: float = 0.06,
    n_steps: int = 40,
    es_pa: float = 200e9,
    fy_pa: float = 345e6,
    fc_pa: float = 28e6,
    hardening_b: float = 0.002,
) -> dict[str, Any]:
    """Compute M-kappa curve by solving axial equilibrium sum(sigma_i * A_i) = P at each curvature."""
    if not fibers or n_steps < 2 or max_curvature <= 0.0:
        raise ValueError("fibers, n_steps >= 2, and max_curvature > 0 are required.")

    curvatures = np.linspace(0.0, float(max_curvature), int(n_steps) + 1)
    moments = np.zeros_like(curvatures)
    ei_tangents = np.zeros_like(curvatures)
    eps0 = 0.0

    for idx, kappa in enumerate(curvatures):
        for _ in range(40):
            p_int = 0.0
            m_int = 0.0
            ea_tan = 0.0
            ei_tan = 0.0
            for fib in fibers:
                eps = eps0 - kappa * fib.y
                if fib.material == "steel":
                    sig, e_t = _steel_stress_tangent(eps, es_pa, fy_pa, b=hardening_b)
                else:
                    sig, e_t = _concrete_stress_tangent(eps, fc_pa)
                p_int += sig * fib.area
                m_int += -sig * fib.area * fib.y
                ea_tan += e_t * fib.area
                ei_tan += e_t * fib.area * (fib.y ** 2)
            res = axial_load_n - p_int
            if abs(res) <= max(abs(axial_load_n), 1.0) * 1e-7:
                moments[idx] = m_int
                ei_tangents[idx] = ei_tan
                break
            if ea_tan <= 1e-6:
                moments[idx] = m_int
                ei_tangents[idx] = ei_tan
                break
            eps0 += res / ea_tan

    return {
        "curvatures_1_per_m": curvatures.tolist(),
        "moments_nm": moments.tolist(),
        "max_moment_nm": float(np.max(np.abs(moments))),
        "initial_ei_nm2": float(ei_tangents[0]),
        "solver_version": "fiber-section-nr-v1",
        "timestamp_utc": utc_timestamp_now(),
    }

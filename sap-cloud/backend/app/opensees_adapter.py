from __future__ import annotations

import importlib.util
from typing import Any

import numpy as np


def is_opensees_available() -> bool:
    """Return True if openseespy is importable in the active Python environment."""
    return importlib.util.find_spec("openseespy") is not None


class OpenSeesAdapter:
    """Adapter for independent OpenSeesPy structural verification and nonlinear comparisons."""

    def capability_status(self) -> dict[str, Any]:
        available = is_opensees_available()
        return {
            "engine": "openseespy",
            "available": available,
            "reason": (
                "OpenSeesPy detected and ready for independent verification."
                if available
                else "OpenSeesPy is not installed in this environment; advanced OpenSees execution is unavailable."
            ),
        }

    def run_cantilever_static(
        self,
        length: float,
        elastic_modulus: float,
        second_moment: float,
        area: float,
        tip_load: float,
    ) -> dict[str, float]:
        """Solve a 2D Euler-Bernoulli cantilever with OpenSeesPy elasticBeamColumn."""
        if not is_opensees_available():
            raise RuntimeError(
                "OpenSeesPy is not installed in this environment; advanced OpenSees execution is unavailable."
            )
        import openseespy.opensees as ops

        ops.wipe()
        ops.model("basic", "-ndm", 2, "-ndf", 3)
        ops.node(1, 0.0, 0.0)
        ops.node(2, float(length), 0.0)
        ops.fix(1, 1, 1, 1)
        ops.geomTransf("Linear", 1)
        ops.element("elasticBeamColumn", 1, 1, 2, float(area), float(elastic_modulus), float(second_moment), 1)
        ops.timeSeries("Linear", 1)
        ops.pattern("Plain", 1, 1)
        ops.load(2, 0.0, -float(tip_load), 0.0)
        ops.constraints("Plain")
        ops.numberer("Plain")
        ops.system("BandGeneral")
        ops.test("NormDispIncr", 1e-12, 10)
        ops.algorithm("Linear")
        ops.integrator("LoadControl", 1.0)
        ops.analysis("Static")
        ops.analyze(1)
        ops.reactions()
        disp_y = abs(float(ops.nodeDisp(2, 2)))
        moment_z = abs(float(ops.nodeReaction(1, 3)))
        ops.wipe()
        return {"tip_displacement": disp_y, "fixed_end_moment": moment_z}

    def run_sdof_hht_comparison(
        self,
        mass: float,
        stiffness: float,
        damping: float,
        yield_force: float,
        post_yield_ratio: float,
        f_hist: np.ndarray,
        dt: float,
        alpha_os: float = 0.9,
    ) -> dict[str, Any]:
        """Run an independent 1-DOF bilinear Steel01 HHT-alpha time-history in OpenSeesPy."""
        if not is_opensees_available():
            raise RuntimeError(
                "OpenSeesPy is not installed in this environment; advanced OpenSees execution is unavailable."
            )
        import openseespy.opensees as ops

        f_arr = np.asarray(f_hist, dtype=float).reshape(-1)
        ops.wipe()
        ops.model("basic", "-ndm", 1, "-ndf", 1)
        ops.node(1, 0.0)
        ops.node(2, 0.0)
        ops.fix(1, 1)
        ops.mass(2, float(mass))
        ops.uniaxialMaterial("Steel01", 1, float(yield_force), float(stiffness), float(post_yield_ratio))
        ops.element("zeroLength", 1, 1, 2, "-mat", 1, "-dir", 1)
        # Apply mass-proportional Rayleigh damping C = alphaM * M = damping
        if mass > 0.0 and damping > 0.0:
            alpha_m = float(damping) / float(mass)
            ops.rayleigh(alpha_m, 0.0, 0.0, 0.0)
        ops.timeSeries("Path", 1, "-dt", float(dt), "-values", *f_arr.tolist())
        ops.pattern("Plain", 1, 1)
        ops.load(2, 1.0)
        ops.constraints("Plain")
        ops.numberer("Plain")
        ops.system("BandGeneral")
        ops.test("NormDispIncr", 1e-10, 30)
        ops.algorithm("Newton")
        ops.integrator("HHT", float(alpha_os))
        ops.analysis("Transient")

        u_hist = [0.0]
        for _ in range(len(f_arr) - 1):
            ok = ops.analyze(1, float(dt))
            if ok != 0:
                ops.wipe()
                raise RuntimeError("OpenSeesPy HHT transient step failed to converge.")
            u_hist.append(float(ops.nodeDisp(2, 1)))
        ops.wipe()
        u_np = np.asarray(u_hist, dtype=float)
        return {
            "u": u_np,
            "peak_displacement": float(np.max(np.abs(u_np))),
            "residual_displacement": float(u_np[-1]),
        }

    def run_nonlinear_time_history(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self.run_sdof_hht_comparison(*args, **kwargs)

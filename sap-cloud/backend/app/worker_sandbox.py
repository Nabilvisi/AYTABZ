from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from sap_cloud_shared import StructuralModel

from .analysis import linear_static_detailed, modal_analysis_detailed
from .dynamics import linear_time_history
from .frequency import psd_analysis, steady_state_frf


def execute_solver_task(analysis_type: str, model_dict: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
    """Execute a structural analysis task inside the worker process."""
    model = StructuralModel.model_validate(model_dict)
    if analysis_type == "linear_static":
        return linear_static_detailed(model).model_dump()
    if analysis_type == "modal":
        return modal_analysis_detailed(model, max_modes=int(options.get("max_modes", 6)))
    if analysis_type == "time_history":
        return linear_time_history(
            model,
            dt=float(options.get("dt", 0.01)),
            duration_s=float(options.get("duration_s", 2.0)),
            damping_ratio=float(options.get("damping_ratio", 0.05)),
        ).model_dump()
    if analysis_type == "steady_state":
        return steady_state_frf(model).model_dump()
    if analysis_type == "psd":
        return psd_analysis(model).model_dump()
    raise ValueError(f"Unsupported analysis_type '{analysis_type}'")


def run_sandboxed_solver(
    analysis_type: str,
    model_dict: dict[str, Any],
    options: dict[str, Any] | None = None,
    timeout_s: float | None = None,
) -> dict[str, Any]:
    """Run solver in an isolated subprocess with bounded timeout and JSON stdin/stdout IPC."""
    effective_timeout = timeout_s if timeout_s is not None else float(os.getenv("SAP_WORKER_TIMEOUT_S", "30"))
    backend_dir = Path(__file__).resolve().parent.parent
    shared_py_dir = backend_dir.parent / "shared" / "python"
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    parts = [str(backend_dir), str(shared_py_dir)]
    if existing_pp:
        parts.append(existing_pp)
    env["PYTHONPATH"] = os.pathsep.join(parts)

    payload = json.dumps({
        "analysis_type": analysis_type,
        "model": model_dict,
        "options": options or {},
    })
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "app.worker_sandbox"],
            input=payload,
            text=True,
            capture_output=True,
            cwd=str(backend_dir),
            env=env,
            timeout=effective_timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError(f"Sandboxed solver exceeded timeout of {effective_timeout:.1f} s.") from exc

    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout or "Unknown worker error").strip()
        raise RuntimeError(f"Sandboxed solver failed (exit {proc.returncode}): {err_msg}")

    out = json.loads(proc.stdout)
    if not out.get("ok"):
        raise ValueError(out.get("error", "Solver returned an error."))
    return out["result"]


def _main() -> int:
    try:
        raw = sys.stdin.read()
        req = json.loads(raw)
        result = execute_solver_task(
            str(req["analysis_type"]),
            req["model"],
            req.get("options") or {},
        )
        sys.stdout.write(json.dumps({"ok": True, "result": result}))
        return 0
    except Exception as exc:
        sys.stdout.write(json.dumps({"ok": False, "error": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(_main())

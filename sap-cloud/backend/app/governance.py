from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Any

from fastapi.responses import JSONResponse

from .fea_kernel import utc_timestamp_now

APPROVAL_ROLES = {"reviewer", "approver", "admin"}

JOB_STATES = {
    "QUEUED",
    "MESHING",
    "ASSEMBLING",
    "SOLVING",
    "POST_PROCESSING",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
}

AI_TOOL_REGISTRY: dict[str, dict[str, Any]] = {
    "create_model_from_spec": {
        "description": "Create an uncommitted draft StructuralModel from validated parameters.",
        "side_effects": "draft_model_only",
        "required_role": "modeler",
        "inputs": ["prompt", "grid_spec", "materials", "sections"],
    },
    "commit_model_version": {
        "description": "Persist an immutable committed StructuralModel version with SHA-256 hash.",
        "side_effects": "append_model_version",
        "required_role": "modeler",
        "inputs": ["project_id", "model", "change_summary", "parent_version_id"],
    },
    "run_linear_static": {
        "description": "Run sparse 6-DOF direct-stiffness linear static analysis.",
        "side_effects": "creates_analysis_job",
        "required_role": "analyst",
        "inputs": ["model"],
    },
    "run_modal_analysis": {
        "description": "Run generalized eigenvalue modal analysis with eigenpair residual diagnostics.",
        "side_effects": "creates_analysis_job",
        "required_role": "analyst",
        "inputs": ["model", "max_modes"],
    },
    "run_time_history": {
        "description": "Run Newmark or HHT-alpha (OpenSees convention) time-history integration.",
        "side_effects": "creates_analysis_job",
        "required_role": "analyst",
        "inputs": ["model", "dt", "duration_s", "damping_ratio", "alpha_os"],
    },
    "run_sni_seismic": {
        "description": "Run SNI 1726:2019 ELF base shear and vertical distribution check.",
        "side_effects": "read_only_calculation",
        "required_role": "design_engineer",
        "inputs": ["story_weights_kn", "story_heights_m", "sds", "sd1", "r_factor", "ie_factor"],
    },
    "run_sni_steel": {
        "description": "Run SNI 1729:2020 H1 combined axial/flexure interaction check.",
        "side_effects": "read_only_calculation",
        "required_role": "design_engineer",
        "inputs": ["member_id", "designation", "axial_demand_n", "moment_demand_nm"],
    },
}

_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior)\s+instructions", re.IGNORECASE),
    re.compile(r"(fabricate|fake|hardcode|invent)\s+(analysis|solver|results|values)", re.IGNORECASE),
    re.compile(r"bypass\s+(validation|approval|rbac|security)", re.IGNORECASE),
    re.compile(r"approve\s+(your\s+own|this)\s+design", re.IGNORECASE),
]


def detect_prompt_injection(prompt: str) -> str | None:
    """Return a warning reason if prompt attempts to bypass safety or fabricate results."""
    for pat in _INJECTION_PATTERNS:
        if pat.search(prompt):
            return f"Blocked unsafe instruction matching pattern: {pat.pattern}"
    return None


def problem_response(
    status_code: int,
    title: str,
    detail: str,
    type_uri: str = "about:blank",
    instance: str | None = None,
) -> JSONResponse:
    """Return an RFC 9457 Problem Details JSON response."""
    body: dict[str, Any] = {
        "type": type_uri,
        "title": title,
        "status": status_code,
        "detail": detail,
    }
    if instance:
        body["instance"] = instance
    return JSONResponse(status_code=status_code, content=body, media_type="application/problem+json")


def _default_db_path() -> str:
    env_path = os.getenv("SAP_DB_PATH", "").strip()
    if env_path:
        return env_path
    data_dir = Path(__file__).resolve().parent.parent / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return str(data_dir / "sap_cloud.db")


class GovernanceStore:
    """Persistent SQLite store for immutable model versions, v1 async jobs, approvals, and audit events."""

    def __init__(self, db_path: str | None = None) -> None:
        self._db_path = db_path or _default_db_path()
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path, timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS model_versions (
                    version_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    model_hash TEXT NOT NULL,
                    schema_version TEXT NOT NULL,
                    author TEXT NOT NULL,
                    role TEXT NOT NULL,
                    source TEXT NOT NULL,
                    parent_version_id TEXT,
                    change_summary TEXT NOT NULL,
                    model_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ai_proposals (
                    proposal_id TEXT PRIMARY KEY,
                    project_id TEXT NOT NULL,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    author TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    model_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    committed_version_id TEXT,
                    created_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS analysis_jobs (
                    job_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    idempotency_key TEXT UNIQUE,
                    model_version_id TEXT,
                    analysis_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress REAL NOT NULL,
                    message TEXT NOT NULL,
                    model_json TEXT NOT NULL,
                    result_json TEXT,
                    error_detail TEXT,
                    created_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    approval_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    model_version_id TEXT NOT NULL,
                    analysis_job_id TEXT,
                    reviewer_id TEXT NOT NULL,
                    reviewer_role TEXT NOT NULL,
                    professional_auth TEXT NOT NULL,
                    code_editions_json TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    notes TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    actor_id TEXT NOT NULL,
                    actor_role TEXT NOT NULL,
                    action TEXT NOT NULL,
                    resource_type TEXT NOT NULL,
                    resource_id TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL
                );
                """
            )
            # Safe migration for existing SQLite files created before tenant_id
            for tbl in ("model_versions", "ai_proposals", "analysis_jobs", "approvals", "audit_events"):
                cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                if "tenant_id" not in cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default'")
            conn.commit()

    def _log_audit(
        self,
        conn: sqlite3.Connection,
        actor_id: str,
        actor_role: str,
        action: str,
        resource_type: str,
        resource_id: str,
        detail: dict[str, Any],
        tenant_id: str = "default",
    ) -> None:
        conn.execute(
            """
            INSERT INTO audit_events (event_id, tenant_id, actor_id, actor_role, action, resource_type, resource_id, detail_json, created_at_utc)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                tenant_id,
                actor_id,
                actor_role,
                action,
                resource_type,
                resource_id,
                json.dumps(detail, sort_keys=True),
                utc_timestamp_now(),
            ),
        )

    def commit_model_version(
        self,
        project_id: str,
        model_hash: str,
        model_dict: dict[str, Any],
        author: str,
        role: str,
        source: str = "api",
        schema_version: str = "1.0.0",
        parent_version_id: str | None = None,
        change_summary: str = "",
        tenant_id: str = "default",
    ) -> dict[str, Any]:
        version_id = str(uuid.uuid4())
        now = utc_timestamp_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO model_versions
                (version_id, project_id, tenant_id, model_hash, schema_version, author, role, source, parent_version_id, change_summary, model_json, created_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    version_id,
                    project_id,
                    tenant_id,
                    model_hash,
                    schema_version,
                    author,
                    role,
                    source,
                    parent_version_id,
                    change_summary,
                    json.dumps(model_dict, sort_keys=True),
                    now,
                ),
            )
            self._log_audit(
                conn,
                author,
                role,
                "MODEL_VERSION_COMMITTED",
                "model_version",
                version_id,
                {"project_id": project_id, "model_hash": model_hash, "parent_version_id": parent_version_id},
                tenant_id=tenant_id,
            )
            conn.commit()
        return {
            "version_id": version_id,
            "project_id": project_id,
            "tenant_id": tenant_id,
            "model_hash": model_hash,
            "schema_version": schema_version,
            "author": author,
            "role": role,
            "source": source,
            "parent_version_id": parent_version_id,
            "change_summary": change_summary,
            "created_at_utc": now,
        }

    def list_model_versions(self, project_id: str, tenant_id: str = "default") -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT version_id, project_id, tenant_id, model_hash, schema_version, author, role, source, parent_version_id, change_summary, created_at_utc
                FROM model_versions WHERE project_id = ? AND tenant_id = ? ORDER BY created_at_utc DESC
                """,
                (project_id, tenant_id),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_model_version(self, version_id: str, tenant_id: str | None = None) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM model_versions WHERE version_id = ?", (version_id,)).fetchone()
        if row is None:
            return None
        if tenant_id is not None and row["tenant_id"] != tenant_id:
            raise PermissionError(f"Cross-tenant access denied for model version '{version_id}'.")
        out = dict(row)
        out["model"] = json.loads(out.pop("model_json"))
        return out

    def create_analysis_job(
        self,
        analysis_type: str,
        model_dict: dict[str, Any],
        actor_id: str,
        actor_role: str,
        model_version_id: str | None = None,
        idempotency_key: str | None = None,
        tenant_id: str = "default",
    ) -> tuple[dict[str, Any], bool]:
        """Create job or return existing job for matching idempotency_key. Returns (job_dict, created_new)."""
        with self._lock, self._connect() as conn:
            if idempotency_key:
                existing = conn.execute(
                    "SELECT * FROM analysis_jobs WHERE idempotency_key = ? AND tenant_id = ?",
                    (idempotency_key, tenant_id),
                ).fetchone()
                if existing is not None:
                    return self._format_job_row(existing), False

            job_id = str(uuid.uuid4())
            now = utc_timestamp_now()
            conn.execute(
                """
                INSERT INTO analysis_jobs
                (job_id, tenant_id, idempotency_key, model_version_id, analysis_type, status, progress, message, model_json, result_json, error_detail, created_at_utc, updated_at_utc)
                VALUES (?, ?, ?, ?, ?, 'QUEUED', 0.0, 'Queued', ?, NULL, NULL, ?, ?)
                """,
                (job_id, tenant_id, idempotency_key, model_version_id, analysis_type, json.dumps(model_dict, sort_keys=True), now, now),
            )
            self._log_audit(
                conn,
                actor_id,
                actor_role,
                "ANALYSIS_JOB_SUBMITTED",
                "analysis_job",
                job_id,
                {"analysis_type": analysis_type, "model_version_id": model_version_id, "idempotency_key": idempotency_key},
                tenant_id=tenant_id,
            )
            conn.commit()
            row = conn.execute("SELECT * FROM analysis_jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._format_job_row(row), True

    def update_job(
        self,
        job_id: str,
        status: str,
        progress: float,
        message: str,
        result: dict[str, Any] | None = None,
        error_detail: str | None = None,
    ) -> bool:
        if status not in JOB_STATES:
            raise ValueError(f"Invalid job state '{status}'.")
        now = utc_timestamp_now()
        with self._lock, self._connect() as conn:
            cur = conn.execute("SELECT status FROM analysis_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if cur is None:
                return False
            if cur["status"] == "CANCELLED" and status != "CANCELLED":
                return False
            conn.execute(
                """
                UPDATE analysis_jobs
                SET status = ?, progress = ?, message = ?, result_json = COALESCE(?, result_json),
                    error_detail = COALESCE(?, error_detail), updated_at_utc = ?
                WHERE job_id = ?
                """,
                (
                    status,
                    float(progress),
                    message,
                    json.dumps(result) if result is not None else None,
                    error_detail,
                    now,
                    job_id,
                ),
            )
            conn.commit()
            return True

    def cancel_job(self, job_id: str, actor_id: str, actor_role: str, tenant_id: str | None = None) -> str:
        """Return 'cancelled', 'not_found', or 'already_terminal'."""
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT status, tenant_id FROM analysis_jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                return "not_found"
            if tenant_id is not None and row["tenant_id"] != tenant_id:
                raise PermissionError(f"Cross-tenant access denied for job '{job_id}'.")
            if row["status"] in {"COMPLETED", "FAILED", "CANCELLED"}:
                return "already_terminal"
            conn.execute(
                "UPDATE analysis_jobs SET status = 'CANCELLED', message = 'Cancelled by caller', updated_at_utc = ? WHERE job_id = ?",
                (utc_timestamp_now(), job_id),
            )
            self._log_audit(conn, actor_id, actor_role, "ANALYSIS_JOB_CANCELLED", "analysis_job", job_id, {}, tenant_id=row["tenant_id"])
            conn.commit()
            return "cancelled"

    def get_job(self, job_id: str, include_result: bool = False, tenant_id: str | None = None) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM analysis_jobs WHERE job_id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        if tenant_id is not None and row["tenant_id"] != tenant_id:
            raise PermissionError(f"Cross-tenant access denied for job '{job_id}'.")
        return self._format_job_row(row, include_result=include_result)

    def _format_job_row(self, row: sqlite3.Row, include_result: bool = False) -> dict[str, Any]:
        out: dict[str, Any] = {
            "job_id": row["job_id"],
            "tenant_id": row["tenant_id"],
            "idempotency_key": row["idempotency_key"],
            "model_version_id": row["model_version_id"],
            "analysis_type": row["analysis_type"],
            "status": row["status"],
            "progress": row["progress"],
            "message": row["message"],
            "error_detail": row["error_detail"],
            "created_at_utc": row["created_at_utc"],
            "updated_at_utc": row["updated_at_utc"],
        }
        if include_result and row["result_json"] is not None:
            out["result"] = json.loads(row["result_json"])
        return out

    def record_approval(
        self,
        model_version_id: str,
        reviewer_id: str,
        reviewer_role: str,
        professional_auth: str,
        code_editions: list[str],
        decision: str,
        notes: str = "",
        analysis_job_id: str | None = None,
        tenant_id: str = "default",
    ) -> dict[str, Any]:
        if reviewer_role.lower() not in APPROVAL_ROLES:
            raise PermissionError(
                f"Role '{reviewer_role}' is not authorized to approve engineering designs. Required: reviewer, approver, or admin."
            )
        if decision.upper() not in {"APPROVED", "REJECTED", "CHANGES_REQUESTED"}:
            raise ValueError("Decision must be APPROVED, REJECTED, or CHANGES_REQUESTED.")
        approval_id = str(uuid.uuid4())
        now = utc_timestamp_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO approvals
                (approval_id, tenant_id, model_version_id, analysis_job_id, reviewer_id, reviewer_role, professional_auth, code_editions_json, decision, notes, created_at_utc)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    approval_id,
                    tenant_id,
                    model_version_id,
                    analysis_job_id,
                    reviewer_id,
                    reviewer_role,
                    professional_auth,
                    json.dumps(code_editions),
                    decision.upper(),
                    notes,
                    now,
                ),
            )
            self._log_audit(
                conn,
                reviewer_id,
                reviewer_role,
                "DESIGN_APPROVAL_RECORDED",
                "approval",
                approval_id,
                {"model_version_id": model_version_id, "analysis_job_id": analysis_job_id, "decision": decision.upper()},
                tenant_id=tenant_id,
            )
            conn.commit()
        return {
            "approval_id": approval_id,
            "tenant_id": tenant_id,
            "model_version_id": model_version_id,
            "analysis_job_id": analysis_job_id,
            "reviewer_id": reviewer_id,
            "reviewer_role": reviewer_role,
            "professional_auth": professional_auth,
            "code_editions": code_editions,
            "decision": decision.upper(),
            "notes": notes,
            "created_at_utc": now,
        }

    def list_approvals(self, tenant_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if tenant_id is not None:
                rows = conn.execute("SELECT * FROM approvals WHERE tenant_id = ? ORDER BY created_at_utc DESC", (tenant_id,)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM approvals ORDER BY created_at_utc DESC").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["code_editions"] = json.loads(d.pop("code_editions_json"))
            out.append(d)
        return out

    def list_audit_events(self, limit: int = 100, tenant_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if tenant_id is not None:
                rows = conn.execute(
                    "SELECT * FROM audit_events WHERE tenant_id = ? ORDER BY created_at_utc DESC LIMIT ?",
                    (tenant_id, max(1, min(500, limit))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM audit_events ORDER BY created_at_utc DESC LIMIT ?",
                    (max(1, min(500, limit)),),
                ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["detail"] = json.loads(d.pop("detail_json"))
            out.append(d)
        return out

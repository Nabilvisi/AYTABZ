"""Milestone M6/M7 governance, immutable versioning, RBAC approval, and OpenAPI v1 async job API tests."""

import time

from fastapi.testclient import TestClient

from app.governance import GovernanceStore
from app.main import app, set_governance_store


def _cantilever_model() -> dict:
    w = 0.1
    h = (12.0 * 8e-5 / w) ** (1.0 / 3.0)
    return {
        "name": "Gov test cantilever",
        "units": "SI",
        "materials": [{"id": "STEEL", "name": "Steel", "elastic_modulus": 200e9, "shear_modulus": 77e9, "poisson_ratio": 0.3, "density": 0.0}],
        "frame_sections": [{"kind": "rectangular", "id": "SEC", "material_id": "STEEL", "width": w, "height": h}],
        "restraints": [{"id": "FIX", "fixed": [True, True, True, True, True, True]}],
        "joints": [
            {"id": "FIXED-END", "position": [0.0, 0.0, 0.0], "restraint_id": "FIX"},
            {"id": "FREE-END", "position": [6.0, 0.0, 0.0]},
        ],
        "frames": [{"id": "CANT", "joint_i_id": "FIXED-END", "joint_j_id": "FREE-END", "section_id": "SEC"}],
        "load_patterns": [{"id": "LOAD", "name": "Tip", "type": "OTHER", "self_weight_multiplier": 0.0}],
        "load_cases": [{"id": "LC1", "name": "Tip", "type": "linear_static", "load_patterns": {"LOAD": 1.0}}],
        "joint_loads": [{"id": "JL1", "joint_id": "FREE-END", "pattern_id": "LOAD", "values": [0.0, 0.0, -10000.0, 0.0, 0.0, 0.0]}],
    }


def test_immutable_versions_v1_async_jobs_rbac_and_rfc9457(tmp_path) -> None:
    store = GovernanceStore(db_path=str(tmp_path / "test_gov.db"))
    set_governance_store(store)
    client = TestClient(app)

    # 1. Commit immutable model version v1 and child v2
    v1 = client.post(
        "/v1/models/proj-1/versions",
        json={"model": _cantilever_model(), "change_summary": "Initial cantilever"},
        headers={"X-User-Id": "alice", "X-User-Role": "modeler"},
    )
    assert v1.status_code == 201
    v1_id = v1.json()["version_id"]

    v2 = client.post(
        "/v1/models/proj-1/versions",
        json={"model": _cantilever_model(), "parent_version_id": v1_id, "change_summary": "Reviewed copy"},
        headers={"X-User-Id": "alice", "X-User-Role": "modeler"},
    )
    assert v2.status_code == 201
    assert v2.json()["parent_version_id"] == v1_id

    listed = client.get("/v1/models/proj-1/versions")
    assert listed.status_code == 200
    assert len(listed.json()["versions"]) == 2

    # Missing version -> 404 RFC 9457
    missing_v = client.get("/v1/models/versions/does-not-exist")
    assert missing_v.status_code == 404
    assert missing_v.headers["content-type"].startswith("application/problem+json")

    # 2. Submit async v1 job -> 202 Accepted + Location + idempotency
    sub1 = client.post(
        "/v1/analysis-jobs",
        json={"model": _cantilever_model(), "analysis_type": "linear_static", "model_version_id": v1_id},
        headers={"Idempotency-Key": "idem-001", "X-User-Id": "bob", "X-User-Role": "analyst"},
    )
    assert sub1.status_code == 202
    job_id = sub1.json()["job_id"]
    assert sub1.headers["location"] == f"/v1/analysis-jobs/{job_id}"

    sub_dup = client.post(
        "/v1/analysis-jobs",
        json={"model": _cantilever_model(), "analysis_type": "linear_static", "model_version_id": v1_id},
        headers={"Idempotency-Key": "idem-001", "X-User-Id": "bob", "X-User-Role": "analyst"},
    )
    assert sub_dup.status_code == 202
    assert sub_dup.json()["job_id"] == job_id

    # Poll until COMPLETED
    for _ in range(30):
        st = client.get(f"/v1/analysis-jobs/{job_id}")
        assert st.status_code == 200
        if st.json()["status"] in {"COMPLETED", "FAILED"}:
            break
        time.sleep(0.05)
    assert st.json()["status"] == "COMPLETED"

    res = client.get(f"/v1/analysis-jobs/{job_id}/results")
    assert res.status_code == 200
    assert abs(res.json()["result"]["max_displacement_m"] - 0.045) < 1e-4

    # Cannot cancel already completed job -> 409 RFC 9457
    canc_done = client.delete(f"/v1/analysis-jobs/{job_id}")
    assert canc_done.status_code == 409
    assert canc_done.headers["content-type"].startswith("application/problem+json")

    # Missing job -> 404 RFC 9457
    miss_j = client.get("/v1/analysis-jobs/missing-id")
    assert miss_j.status_code == 404
    assert miss_j.headers["content-type"].startswith("application/problem+json")

    # 3. RBAC approval: modeler forbidden (403 RFC 9457), approver allowed (201)
    denied = client.post(
        "/v1/approvals",
        json={"model_version_id": v1_id, "analysis_job_id": job_id, "professional_auth": "NONE", "code_editions": ["SNI 1729:2020"], "decision": "APPROVED"},
        headers={"X-User-Id": "alice", "X-User-Role": "modeler"},
    )
    assert denied.status_code == 403
    assert denied.headers["content-type"].startswith("application/problem+json")

    approved = client.post(
        "/v1/approvals",
        json={"model_version_id": v1_id, "analysis_job_id": job_id, "professional_auth": "SKA-MADYA-001", "code_editions": ["SNI 1726:2019", "SNI 1729:2020"], "decision": "APPROVED", "notes": "Verified"},
        headers={"X-User-Id": "carol", "X-User-Role": "approver"},
    )
    assert approved.status_code == 201
    assert approved.json()["decision"] == "APPROVED"

    audits = client.get("/v1/audit-events")
    assert audits.status_code == 200
    assert any(e["action"] == "DESIGN_APPROVAL_RECORDED" for e in audits.json()["events"])

    # 4. AI tool registry & SNI endpoints
    tools = client.get("/v1/ai/tools")
    assert tools.status_code == 200
    assert "run_sni_seismic" in tools.json()["tools"]

    codes = client.get("/design/codes")
    assert codes.status_code == 200
    assert "SNI 1726:2019" in codes.json()["codes"]

    seis = client.post(
        "/design/sni/seismic",
        json={
            "story_weights_kn": [4000, 4000, 4000, 4000, 4000],
            "story_heights_m": [4, 4, 4, 4, 4],
            "sds": 0.90,
            "sd1": 0.50,
            "r_factor": 8.0,
            "ie_factor": 1.0,
        },
    )
    assert seis.status_code == 200
    assert abs(seis.json()["base_shear_kn"] - 1571.6) / 1571.6 <= 0.005

    stl = client.post(
        "/design/sni/steel",
        json={"member_id": "C1", "pr_kn": 400.0, "pc_kn": 1000.0, "mrx_knm": 595.0, "mcx_knm": 1000.0},
    )
    assert stl.status_code == 200
    assert abs(stl.json()["utilization_ratio"] - 0.9288) <= 0.001

    opt = client.post(
        "/design/sni/optimize",
        json={"axial_demand_n": 150000.0, "moment_demand_nm": 180000.0},
    )
    assert opt.status_code == 200
    assert opt.json()["found"] is True

    cb = client.post(
        "/design/sni/concrete-beam",
        json={"member_id": "B1", "width_m": 0.35, "depth_m": 0.60, "factored_moment_knm": 180.0, "factored_shear_kn": 110.0},
    )
    assert cb.status_code == 200
    assert cb.json()["status"] == "PASS"

    cc = client.post(
        "/design/sni/concrete-column",
        json={"member_id": "C1", "width_m": 0.45, "depth_m": 0.45, "axial_demand_kn": 900.0, "moment_demand_knm": 120.0},
    )
    assert cc.status_code == 200
    assert cc.json()["status"] == "PASS"

    ss = client.post(
        "/design/sni/seismic-steel",
        json={"member_id": "C1", "designation": "W14X68", "ductility_class": "SMF", "sum_mpc_knm": 1400.0, "sum_mpb_knm": 1000.0},
    )
    assert ss.status_code == 200
    assert ss.json()["status"] == "PASS"


def test_oidc_bearer_auth_and_tenant_isolation(tmp_path, monkeypatch) -> None:
    from app.auth import create_hs256_jwt

    store = GovernanceStore(db_path=str(tmp_path / "oidc_gov.db"))
    set_governance_store(store)
    monkeypatch.setenv("SAP_AUTH_MODE", "oidc_hs256")
    monkeypatch.setenv("SAP_OIDC_HS256_SECRET", "test-secret-key-123")

    client = TestClient(app)

    # Missing Bearer token -> 401 RFC 9457
    no_tok = client.get("/v1/models/proj-a/versions")
    assert no_tok.status_code == 401
    assert no_tok.headers["content-type"].startswith("application/problem+json")

    # Expired token -> 401 RFC 9457
    expired = create_hs256_jwt(
        {"sub": "u1", "role": "modeler", "tenant_id": "tenant-a", "exp": time.time() - 60},
        "test-secret-key-123",
    )
    exp_resp = client.get("/v1/models/proj-a/versions", headers={"Authorization": f"Bearer {expired}"})
    assert exp_resp.status_code == 401

    # Valid tenant-a token commits version
    tok_a = create_hs256_jwt(
        {"sub": "alice", "role": "modeler", "tenant_id": "tenant-a", "exp": time.time() + 300},
        "test-secret-key-123",
    )
    comm = client.post(
        "/v1/models/proj-a/versions",
        json={"model": _cantilever_model(), "change_summary": "Tenant A"},
        headers={"Authorization": f"Bearer {tok_a}"},
    )
    assert comm.status_code == 201
    vid = comm.json()["version_id"]

    # Tenant B cannot read Tenant A's version -> 403 RFC 9457
    tok_b = create_hs256_jwt(
        {"sub": "mallory", "role": "approver", "tenant_id": "tenant-b", "exp": time.time() + 300},
        "test-secret-key-123",
    )
    cross = client.get(f"/v1/models/versions/{vid}", headers={"Authorization": f"Bearer {tok_b}"})
    assert cross.status_code == 403
    assert cross.headers["content-type"].startswith("application/problem+json")


def test_sandboxed_worker_executes_isolated_subprocess() -> None:
    from app.worker_sandbox import run_sandboxed_solver

    res = run_sandboxed_solver("linear_static", _cantilever_model(), {})
    assert abs(res["max_displacement_m"] - 0.045) < 1e-4

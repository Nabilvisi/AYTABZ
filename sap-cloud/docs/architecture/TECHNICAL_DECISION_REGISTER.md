# Technical Decision Register

This register records decisions needed to keep the current `sap-cloud/` work
clean-room, testable, and explicit about capability limits. "Provisional"
decisions describe a safe direction, not a claim that the corresponding
production capability exists.

| ID | Status | Decision | Rationale and evidence | Consequences / follow-up |
|---|---|---|---|---|
| ADR-001 | Accepted | Keep the structural platform isolated under `sap-cloud/`; do not mix it into `rea/` or `reverseengineeranything/`. Implement from published mechanics and standards only. | The repository separates the platform from extracted REA code, and the project has explicit clean-room boundaries. | Keep future platform files in `sap-cloud/`; review dependencies and assets for license compatibility. |
| ADR-002 | Provisional | Treat the canonical model and engineering units as backend/frontend-independent contracts; use canonical SI internally and convert at I/O boundaries. | Consistent internal dimensions reduce unit ambiguity and allow UI and solver evolution independently. Existing Python and TypeScript model/unit code provides a starting point. | Define and test Draft 2020-12 schema parity before claiming one source of truth; extend unit validation beyond enum selection. |
| ADR-003 | Accepted | Retain the Python/FastAPI service and SciPy sparse direct-stiffness solver (`scipy.sparse.lil_matrix` → `csc_matrix` + `spsolve`, `direct-stiffness-sparse-v1`) as the near-term reference implementation; do not claim Rust, WASM, or GPU execution unless implemented and measured. | Existing code provides an executable API and analysis path. Global stiffness assembly was migrated from dense NumPy arrays to `scipy.sparse.csc_matrix` with `spsolve`, explicit singular-system rejection, and relative equilibrium residual reporting (`3.64e-16` on the 6 m cantilever). | Keep analytical reference tests independent of UI; benchmark solver scale before adding Rust/WASM or iterative solvers. |
| ADR-004 | Provisional | Keep the browser UI in Next.js/TypeScript with Three.js-based rendering, and keep rendering strictly separate from numerical analysis. | Existing frontend already has a structural viewport and analysis/report panels. Visualization must never be treated as engineering verification. | Result layers must be populated from actual API response data and linked to model/run IDs. |
| ADR-005 | Accepted | Do not hardcode expected numerical benchmark values into solver logic; put references in tests and compute results through the analysis engine. | The initial acceptance case specifies a closed-form beam reference. The solver must reproduce it, rather than merely display it. | The 6 m cantilever test asserts 45 mm and 60 kN·m from computed displacement and reaction; it must pass before this capability is called verified. |
| ADR-006 | Accepted | Use OpenSees HHT notation internally: `alpha_os ∈ [2/3, 1]`, where `1` is Newmark; map alternative notation by `alpha_alt = alpha_os - 1`. | Implemented in `backend/app/dynamics.py` (`hht_alt_to_opensees`, `hht_opensees_to_alt`, `hht_parameters`, `hht_alpha_integrate`) and exposed via `POST /analysis/hht-alpha`. | Verified by conversion, out-of-range HTTP 422, Newmark equivalence (`alpha_os = 1.0`), and nonlinear hysteresis/refinement benchmarks in `test_ultimate_dynamics_m4.py`. |
| ADR-007 | Provisional | Treat `sap-cloud/shared` as the home for model/unit contracts and avoid coupling those contracts to React components. | The canonical model is consumed by API, solver, UI, imports, and tests; frontend-specific dependencies would make validation and reuse harder. | Keep schema changes backward-aware and test Python/TypeScript compatibility. |
| ADR-008 | Accepted (Baseline) | Implement persistent v1 async analysis-job API (`POST /v1/analysis-jobs` returning `202 Accepted` + `Location`, `Idempotency-Key`, cancellation, RFC 9457 `application/problem+json`) backed by SQLite `GovernanceStore`. | Satisfies the M7 API lifecycle contract locally without requiring external Redis/Postgres during dev/CI. | Swap `GovernanceStore` behind PostgreSQL + isolated worker queue for multi-node cloud production. |
| ADR-009 | Accepted (Baseline) | Persist immutable `model_versions`, `ai_proposals`, `approvals`, and append-only `audit_events` in SQLite (`backend/app/governance.py`, configurable via `SAP_DB_PATH`). | Provides reproducible version hashing, parent lineage, RBAC-gated approvals, and audit trails verified in `test_governance_v1_api.py`. | Add PostgreSQL/S3 migration and backup/recovery runbooks for production deployment. |
| ADR-010 | Accepted | Treat all AI-generated engineering content as an uncommitted proposal; only validated solver/design tools can provide numerical results, and AI cannot approve its own output. | Enforced via `AI_TOOL_REGISTRY`, `detect_prompt_injection`, draft/commit version separation, and RBAC approval checks (403 RFC 9457 for unauthorized roles). | Wire live external OAuth2/OIDC claims instead of request headers before multi-tenant production exposure. |
| ADR-011 | Accepted | Publish a capability as verified only after its own numerical benchmarks pass; separate equation verification from physical validation. | Convergence alone does not establish accuracy, and the supplied research results are not evidence for the current code. | Each benchmark records reference, units, boundary conditions, formulation, configuration, calculated result, error, and execution evidence. |
| ADR-012 | Accepted (Subset) | Build design-code modules as edition-pinned packs (`CODE_REGISTRY` in `backend/app/sni_design.py`) with clause-level calculation traces; do not reproduce copyrighted standards text or tables. | SNI 1726:2019 (ELF 5-story benchmark), SNI 1729:2020 (H1 interaction benchmark + optimizer), and SNI 2847:2019 registry implemented cleanly without copyrighted text. | Complete licensed clause review and full SNI 2847/7860/7972/8460 checks before claiming statutory compliance. |
| ADR-013 | Deferred | Require authentication, tenant/project authorization, isolated solver execution, and audited access before exposing cloud engineering workloads to production users. | CORS is not an authorization boundary; model files and solver resources are sensitive and potentially untrusted. | Add a threat model, secure parser limits, identity provider, sandboxing, secrets management, and security tests. |

## Recorded conflicts and assumptions

1. **HHT-alpha notation:** the reports use both `[-1/3, 0]` and `[2/3, 1]`.
   ADR-006 adopts the OpenSees form and its explicit mapping.
2. **Energy-balance acceptance:** the master prompt gives a 1% target for named
   reference cases, while one research table proposes 5%. The threshold remains
   benchmark-specific until an engineering owner approves it; do not loosen a
   stated gate silently.
3. **Historical benchmark figures:** reported values such as the PSD RMS, fiber
   plastic moment, and SNI worked examples are candidate references only. They
   are not current-code test results unless the original inputs are available,
   the example is independently reconstructed, and the new implementation is
   run.
4. **Missing implementation artifacts:** only the DOCX reports were supplied.
   The referenced OpenAPI YAML, JSON Schema, notebooks, design module, and ZIP
   archive must be obtained or independently reconstructed and clearly labeled.
5. **Current solver scale:** both global stiffness (`K`) and mass (`M`) matrices now use `scipy.sparse.csc_matrix` with `spsolve` and shift-invert `eigsh` (`free.size > 120`). Measured on a 10-story 4x3 bay 3D frame (1,200 free DOFs): assembly 415.2 ms, `spsolve` 32.2 ms, `eigsh` 6-mode modal 92.03 ms. Rust/WASM and GPU execution remain future work.

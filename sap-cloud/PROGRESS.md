# SAP-Cloud Development Progress

Check off each task (`[x]`) as soon as it is implemented and verified with passing tests, and update `HANDOFF.md`.

## Milestone 1: Core Structural Schema, Unit Engine & `.s2k` Parser/Exporter
- [x] **M1.1** Scaffold `sap-cloud/` monorepo (`backend/` with FastAPI + pytest, `frontend/` with Next.js + vitest, `shared/`, `docker-compose.yml`, `.github/workflows/sap-cloud-ci.yml`).
- [x] **M1.2** Implement strict Pydantic v2 + TypeScript shared schema (`StructuralModel`): units, materials, frame sections (I/W-shape, rectangular, circular, AISC catalog), area/shell sections, joints, restraints, springs, rigid diaphragms, frames, areas, load patterns, load cases, load combinations.
- [x] **M1.3** Implement lossless Unit Conversion Engine (canonical internal SI `N, m, kg, s, K` <-> `kN_m_C`, `kip_ft_F`, `kip_in_F`, `Tonf_m_C`).
- [x] **M1.4** Implement `.s2k` ASCII parser and serializer supporting core tables (`PROGRAM CONTROL`, `JOINT COORDINATES`, `MATERIAL PROPERTIES`, `FRAME SECTION PROPERTIES`, `CONNECTIVITY - FRAME`, `CONNECTIVITY - AREA`, `JOINT RESTRAINT ASSIGNMENTS`, `LOAD PATTERN DEFINITIONS`, `FRAME LOADS`, `COMBINATION DEFINITIONS`) with round-trip unit tests.

## Milestone 2: Finite Element Solver Kernel & Verification Suite
- [x] **M2.1** Build Solver Abstraction Layer (`SolverBackend`) with pluggable engines (`PyNiteBackend`, `OpenSeesBackend` / `DirectStiffnessBackend`) and async job runner with progress streaming.
- [x] **M2.2** Implement Linear Static Analysis: 3D frame + shell elements, member releases, rigid offsets, distributed/point/temperature loads, reactions, internal force diagrams ($P, V_2, V_3, T, M_2, M_3$), and combination envelopes.
- [x] **M2.3** Implement Modal Analysis (Eigenvalue + Ritz vectors, periods, frequencies, mass participation ratios) and Response Spectrum Analysis (ASCE 7 / SNI 1726 / Eurocode 8 with CQC/SRSS).
- [x] **M2.4** Implement $P\text{-}\Delta$ Geometric Nonlinearity and Nonlinear Static Pushover (plastic hinges, base shear vs. roof drift capacity curve).
- [x] **M2.5** Write `sap-cloud/tests/benchmarks/` with >= 8 analytical verification tests (cantilever, simply supported UDL, 2D portal frame sway + $P\text{-}\Delta$, 3D truss, clamped plate bending, 3-story shear-building modal frequencies) asserting < 1% error vs. closed-form solutions.
- [x] **M2.6** Add and pass the initial 6 m cantilever acceptance benchmark (10 kN tip load, 45 mm deflection, 60 kN·m fixed-end moment).
- [x] **M2.7** Complete Milestone M1 Closure: migrate global stiffness assembly to `scipy.sparse.csc_matrix` + `spsolve` with singular-system rejection and relative equilibrium residual; add solver provenance metadata (`model_hash`, `solver_version`, `units`, `equilibrium_residual`, `timestamp_utc`); add the 6 m Cantilever Benchmark preset, provenance badge, support reactions table, and report provenance/limitations; verify end-to-end in the browser.
- [x] **M2.8** Milestone M2 (Structural Dynamics): modal diagnostics (`max_eigenpair_residual`, `max_orthogonality_error`, `mass_formulation`), Rayleigh damping, Newmark average-acceleration time-history (`backend/app/dynamics.py`, `POST /analysis/time-history`), and `test_dynamics_m2.py` benchmarks.
- [x] **M2.9** Milestone M3 (Nonlinear Static & OpenSees Gate): `BilinearHingeState` trial/commit/revert, incremental-iterative Newton-Raphson pushover (920 kN cantilever plastic-limit benchmark), `euler_buckling_factor` (`POST /analysis/buckling`), explicit `OpenSeesAdapter` unavailable gate (`backend/app/opensees_adapter.py`), and `test_nonlinear_m3.py`.
- [x] **M2.10** Milestone M4 (Ultimate-Class Dynamics): HHT-$\alpha$ (OpenSees convention $\alpha_{os} \in [2/3, 1]$, `POST /analysis/hht-alpha`), steady-state complex FRF (`POST /analysis/steady-state`), scalar & cross-spectral PSD (`POST /analysis/psd`), capabilities endpoint (`GET /analysis/capabilities`), `test_ultimate_dynamics_m4.py`, and frontend **Time History** + **FRF / PSD** tabs verified live in browser.
- [x] **M2.11** Milestone M5 (Indonesian SNI Design Modules): version-pinned `CODE_REGISTRY` (`SNI 1726:2019`, `SNI 1729:2020`, `SNI 2847:2019`), `sni_1726_seismic_elf`, `sni_1729_steel_interaction`, `optimize_sni_steel_section`, `POST /design/sni/seismic`, `/steel`, `/optimize`, `test_design_codes_m5.py`, and **SNI 1726** UI sub-tab verified live in browser.
- [x] **M2.12** Milestones M6 & M7 Baseline (Governance, Immutable Versioning, RBAC, & OpenAPI v1 Async Jobs): SQLite `GovernanceStore`, `AI_TOOL_REGISTRY`, prompt-injection guard, `POST /v1/models/{project_id}/versions`, `POST /v1/analysis-jobs` (`202 Accepted` + `Location` + `Idempotency-Key` + `DELETE` cancel + RFC 9457 `application/problem+json`), RBAC-enforced `POST /v1/approvals`, append-only `audit_events`, and `test_governance_v1_api.py`.
- [x] **M2.13** Security, Sandboxing, & Extended SNI Modules: OIDC Bearer JWT auth (`backend/app/auth.py`), cross-tenant 403 isolation, subprocess solver worker sandbox (`backend/app/worker_sandbox.py`), Postgres Compose stack, `SNI 2847:2019` beam/column, and `SNI 7860:2020` SMF/SCWB seismic steel (`sni_design.py`, **SNI Codes** UI tab).
- [x] **M2.14** Independent OpenSeesPy, Patch/Modal Benchmarks, Reconstructed Contracts, & IFC/BIM Exchange: installed `openseespy 3.8.0.0`, verified independent OpenSeesPy static cantilever (< 0.1%) & nonlinear `Steel01` HHT-$\alpha$ ($\le 3\%$), Constant-Strain Patch ($\le 0.01\%$), NAFEMS FV2-style beam modal ($\le 2\%$), reconstructed `structural_model.schema.json` (Draft 2020-12) & `structeng_openapi.yaml` (OpenAPI 3.1), and clean-room IFC4 import/export (`bim_exchange.py`, `POST /import/ifc`, `POST /export/ifc`).
- [x] **M2.15** Sparse Mass, `eigsh` Modal Eigensolver, & Repeatable Scale Benchmarks: migrated `AssembledSystem.mass` to `scipy.sparse.csc_matrix`, added shift-invert `eigsh` for systems with `free_dofs > 120` (`fea_kernel.py`), verified `eigsh` vs `eigh` parity in `test_solver_scale_m7.py`, and measured 2×2×2 through 4×3×10 (1,200 free DOFs) timings via `scripts/benchmark_solver_scale.py`.
- [x] **M2.16** Timoshenko Shear-Deformation Beam, Rigid Diaphragm Constraints, & IFC4/Versioning UI: added `Frame.formulation` (`"euler_bernoulli" | "timoshenko"`) and `RigidDiaphragm` penalty coupling in `fea_kernel.py`, verified in `test_timoshenko_and_diaphragm.py`, and wired `Import .ifc`, `Export .ifc`, and the `Versions` (Immutable Versions & RBAC Approvals) modal in `frontend/app/page.tsx` verified live in browser.
- [x] **M2.17** SNI 7972:2020 Connection, Eurocode 2/3 Modules, & Corotational Large-Rotation Frame: added `sni_7972_steel_connection`, `eurocode3_steel_check`, `eurocode2_concrete_beam` (`sni_design.py`, `POST /design/sni/connection`, `/design/eurocode/steel`, `/design/eurocode/concrete`), `corotational_cantilever_analysis` (`nonlinear.py`, `POST /analysis/corotational`), verified against Elastica & design benchmarks, and fixed Approvals table wrapping in `page.tsx`.
- [x] **M2.18** Discretized Fiber-Section $M-\kappa$ & Multi-DOF Frame Newton-Raphson Pushover: created `backend/app/fiber_section.py` (steel bilinear + Hognestad concrete fibers, 2D axial-flexure Newton equilibrium), added `nonlinear_frame_pushover` (`nonlinear.py`), exposed `POST /analysis/fiber-moment-curvature` & `/analysis/frame-pushover`, and verified against analytical $M_p = f_y Z$, Whitney RC block, and independent OpenSeesPy `section('Fiber')` in `test_fiber_and_frame_pushover.py`.
- [x] **M2.19** Refresh the OpenAPI contract for corotational, frame-pushover, fiber moment-curvature, SNI 7972 connection, and Eurocode steel/concrete endpoints; add route-presence regression coverage in `test_contracts_and_bim.py`.
- [x] **M2.20** Implement 3D corotational Euler-Bernoulli frame formulation (`corotational_frame_analysis` with Crisfield triad & SO(3) Rodrigues updates), expose `POST /analysis/corotational-3d`, refresh `structeng_openapi.yaml`, and verify rigid-body invariance, linear parity, Elastica large rotation, and OpenSeesPy `geomTransf Corotational` parity in `test_corotational_3d.py`.

## Milestone 3: Code Design Engine (Steel & Concrete)
- [x] **M3.1** Implement Steel Frame Design Engine (AISC 360-16 LRFD/ASD): slenderness, axial compression/tension, flexural buckling, shear, PMM interaction ratio ($D/C$), and auto-section optimization from AISC W-shape database.
- [x] **M3.2** Implement RC Frame Design Engine (ACI 318-19): required flexural $A_s$, shear stirrups, biaxial column $P\text{-}M_2\text{-}M_3$ capacity check.

## Milestone 4: Cloud 3D CAD/FEA Viewport & Interactive Tables
- [x] **M4.1** Build interactive 3D Three.js viewport: orbit/pan/zoom, grid snap, extruded frame sections, node/member selection, boundary support glyphs, and load arrows.
- [x] **M4.2** Add Result Visualizations: animated deformed shape, animated modal shapes, 3D color-mapped BMD/SFD/AFD overlays, and D/C ratio color map.
- [x] **M4.3** Build Interactive Database Tables panel (synced with `.s2k` import/export and 3D selection) + Calculation Report export (PDF/Markdown/JSON).

## Milestone 5: AI Design Generator & Engineering Chatbot
- [x] **M5.1** Build LLM-agnostic AI Agent backend (OpenAI / Anthropic / Gemini / OpenRouter via env config) with strict structured outputs + tool calling (`create_model_from_spec`, `modify_members`, `import_s2k`, `run_analysis`, `run_steel_design`, `optimize_failing_sections`, `query_member_forces`).
- [x] **M5.2** Implement Prompt-to-Structure Generator: natural language prompt -> validated `StructuralModel` JSON -> sanity checks (connectivity, boundary stability, zero-stiffness check) -> `.s2k` export -> instant 3D render.
- [x] **M5.3** Build Interactive Engineering Chatbot UI docked beside the 3D viewport with bidirectional selection context, iterative redesign, and engineering citations.

## Milestone 6: Engineering & Studio Roadmap
- [x] **M6.1** Add LRFD steel member axial, flexure/LTB, shear, and H1 interaction breakdown fields.
- [x] **M6.2** Add concrete column P-M interaction endpoint and analysis P-M curve data.
- [x] **M6.3** Add multi-case/load-combination detailed envelopes, case results, and story drift fields.
- [x] **M6.4** Add CQC/SRSS response-spectrum combination controls and deterministic modal correlation.
- [x] **M6.5** Replace lumped self-weight with exact consistent local frame fixed-end loads.
- [x] **M6.6** Add immutable model CRUD/history helpers and combination presets.
- [x] **M6.7** Surface steel breakdown, drift, CQC, combinations, and CRUD controls in the studio UI.
- [x] **M6.8** Populate `bf`, `tf`, `tw`, `sx`, and `zx` for every catalog W-shape from AISC Shapes Database v15.0, converted to canonical SI, and verify catalog completeness.
- [x] **M6.9** Recover shell membrane stresses, top/bottom bending-face stresses, bending moments (`M11`, `M22`, `M12`), and transverse-shear resultants (`V13`, `V23`) in common area-local axes; verify constant-strain membrane, pure-bending, and shear cases.
- [x] **M6.10** Add per-load-case combination factor editing, load-case/factored-combination selectors for viewport results, selected-object HUD, and shell top/bottom von Mises contours; preserve full combination station displacements and case/combination shell stresses.
- [ ] **M6.11** Redeploy backend and frontend to Cloud Run after `gcloud` is installed and authenticated (blocked: `gcloud` is not available on this host).

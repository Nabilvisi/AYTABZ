# SAP-Cloud Development Progress

Check off each task (`[x]`) as soon as it is implemented and verified with passing tests, and update `HANDOFF.md`.

## Milestone 1: Core Structural Schema, Unit Engine & `.s2k` Parser/Exporter
- [ ] **M1.1** Scaffold `sap-cloud/` monorepo (`backend/` with FastAPI + pytest, `frontend/` with Next.js + vitest, `shared/`, `docker-compose.yml`, `.github/workflows/sap-cloud-ci.yml`).
- [ ] **M1.2** Implement strict Pydantic v2 + TypeScript shared schema (`StructuralModel`): units, materials, frame sections (I/W-shape, rectangular, circular, AISC catalog), area/shell sections, joints, restraints, springs, rigid diaphragms, frames, areas, load patterns, load cases, load combinations.
- [ ] **M1.3** Implement lossless Unit Conversion Engine (canonical internal SI `N, m, kg, s, K` <-> `kN_m_C`, `kip_ft_F`, `kip_in_F`, `Tonf_m_C`).
- [ ] **M1.4** Implement `.s2k` ASCII parser and serializer supporting core tables (`PROGRAM CONTROL`, `JOINT COORDINATES`, `MATERIAL PROPERTIES`, `FRAME SECTION PROPERTIES`, `CONNECTIVITY - FRAME`, `CONNECTIVITY - AREA`, `JOINT RESTRAINT ASSIGNMENTS`, `LOAD PATTERN DEFINITIONS`, `FRAME LOADS`, `COMBINATION DEFINITIONS`) with round-trip unit tests.

## Milestone 2: Finite Element Solver Kernel & Verification Suite
- [ ] **M2.1** Build Solver Abstraction Layer (`SolverBackend`) with pluggable engines (`PyNiteBackend`, `OpenSeesBackend` / `DirectStiffnessBackend`) and async job runner with progress streaming.
- [ ] **M2.2** Implement Linear Static Analysis: 3D frame + shell elements, member releases, rigid offsets, distributed/point/temperature loads, reactions, internal force diagrams ($P, V_2, V_3, T, M_2, M_3$), and combination envelopes.
- [ ] **M2.3** Implement Modal Analysis (Eigenvalue + Ritz vectors, periods, frequencies, mass participation ratios) and Response Spectrum Analysis (ASCE 7 / SNI 1726 / Eurocode 8 with CQC/SRSS).
- [ ] **M2.4** Implement $P\text{-}\Delta$ Geometric Nonlinearity and Nonlinear Static Pushover (plastic hinges, base shear vs. roof drift capacity curve).
- [ ] **M2.5** Write `sap-cloud/tests/benchmarks/` with >= 8 analytical verification tests (cantilever, simply supported UDL, 2D portal frame sway + $P\text{-}\Delta$, 3D truss, clamped plate bending, 3-story shear-building modal frequencies) asserting < 1% error vs. closed-form solutions.

## Milestone 3: Code Design Engine (Steel & Concrete)
- [ ] **M3.1** Implement Steel Frame Design Engine (AISC 360-16 LRFD/ASD): slenderness, axial compression/tension, flexural buckling, shear, PMM interaction ratio ($D/C$), and auto-section optimization from AISC W-shape database.
- [ ] **M3.2** Implement RC Frame Design Engine (ACI 318-19): required flexural $A_s$, shear stirrups, biaxial column $P\text{-}M_2\text{-}M_3$ capacity check.

## Milestone 4: Cloud 3D CAD/FEA Viewport & Interactive Tables
- [ ] **M4.1** Build interactive 3D Three.js viewport: orbit/pan/zoom, grid snap, extruded frame sections, node/member selection, boundary support glyphs, and load arrows.
- [ ] **M4.2** Add Result Visualizations: animated deformed shape, animated modal shapes, 3D color-mapped BMD/SFD/AFD overlays, and D/C ratio color map.
- [ ] **M4.3** Build Interactive Database Tables panel (synced with `.s2k` import/export and 3D selection) + Calculation Report export (PDF/Markdown/JSON).

## Milestone 5: AI Design Generator & Engineering Chatbot
- [ ] **M5.1** Build LLM-agnostic AI Agent backend (OpenAI / Anthropic / Gemini / OpenRouter via env config) with strict structured outputs + tool calling (`create_model_from_spec`, `modify_members`, `import_s2k`, `run_analysis`, `run_steel_design`, `optimize_failing_sections`, `query_member_forces`).
- [ ] **M5.2** Implement Prompt-to-Structure Generator: natural language prompt -> validated `StructuralModel` JSON -> sanity checks (connectivity, boundary stability, zero-stiffness check) -> `.s2k` export -> instant 3D render.
- [ ] **M5.3** Build Interactive Engineering Chatbot UI docked beside the 3D viewport with bidirectional selection context, iterative redesign, and engineering citations.

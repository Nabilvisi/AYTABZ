# SAP-Cloud Architecture & Specification

Clean-room, cloud-native Structural Analysis & AI Design Studio with CSI SAP2000 `.s2k` interoperability.

## 1. System Layers

### Layer 1: Object Model, Units & `.s2k` Interoperability
- **Physical Objects -> FEA Mesh:** Joints (3D coords, 6-DOF restraints, springs, masses, diaphragms), Frame Objects (1D beams/columns/braces, local axes, releases, end offsets), Area/Shell Objects (3/4-node membrane/plate/shell), Link Objects (isolators, dampers, gap/hook).
- **Canonical Units:** Internal SI (`N, m, kg, s, K`); lossless conversion for `kN_m_C`, `kip_ft_F`, `kip_in_F`, `Tonf_m_C`.
- **`.s2k` ASCII Parser/Exporter:** Supports core database tables (`PROGRAM CONTROL`, `JOINT COORDINATES`, `MATERIAL PROPERTIES`, `FRAME SECTION PROPERTIES`, `CONNECTIVITY - FRAME`, `CONNECTIVITY - AREA`, `JOINT RESTRAINT ASSIGNMENTS`, `LOAD PATTERN DEFINITIONS`, `LOAD CASE DEFINITIONS`, `COMBINATION DEFINITIONS`, `FRAME LOADS`, `AREA LOADS`).

### Layer 2: Numerical FEA Solver Kernel (`sap-cloud/backend`)
- Pluggable `SolverBackend` (`PyNiteFEA`, `OpenSeesPy`, or sparse SciPy Direct Stiffness $\mathbf{K}\mathbf{u} = \mathbf{F}$).
- Phased analyses:
  1. **Linear Static:** Multi-case equilibrium, span-sampled internal forces ($P, V_2, V_3, T, M_2, M_3$), reactions, combinations & envelopes.
  2. **Modal Analysis:** Eigenvalue & Ritz vectors, periods $T_n$, frequencies $f_n$, modal mass participation ratios.
  3. **Response Spectrum Analysis (RSA):** ASCE 7 / SNI 1726 / Eurocode 8 spectra with CQC/SRSS modal combination.
  4. **Geometric Nonlinearity ($P\text{-}\Delta$ / $P\text{-}\delta$):** Geometric stiffness $\mathbf{K}_g$ and iterative Newton-Raphson.
  5. **Nonlinear Static Pushover:** Plastic hinges, displacement control, $V_{\text{base}}$ vs. $\Delta_{\text{roof}}$ capacity curve.
  6. **Dynamic Time-History:** Modal superposition and Newmark-$\beta$ direct integration.

### Layer 3: Automated Code Design Engine
- **Steel (AISC 360-16 LRFD/ASD):** Slenderness, buckling, PMM interaction (H1-1a/b), shear, Direct Analysis Method, W-shape catalog auto-optimization.
- **Concrete (ACI 318-19):** Flexural rebar $A_s$, shear stirrups, biaxial column $P\text{-}M_2\text{-}M_3$ interaction checks.

### Layer 4: Cloud 3D CAD/FEA Frontend (`sap-cloud/frontend`)
- Next.js (App Router, TypeScript, Tailwind CSS) + Three.js (`@react-three/fiber` + `@react-three/drei`).
- 60fps extruded 3D structural viewport, grid snap, support/load glyphs, animated deformed & modal shapes, 3D BMD/SFD/AFD overlays, D/C color map, and interactive database tables synced with `.s2k`.

### Layer 5: AI Design Generator & Engineering Chatbot
- **LLM-Agnostic Agent:** OpenAI / Anthropic / Gemini / OpenRouter via environment configuration.
- **Prompt-to-Model Pipeline:** Natural language -> strict Pydantic/Zod `StructuralModel` JSON -> geometric/stability validation -> `.s2k` export -> instant 3D render.
- **Solver-in-the-Loop Tool Calling:** `create_model_from_spec`, `modify_members`, `import_s2k`, `run_analysis`, `run_steel_design`, `optimize_failing_sections`, `query_member_forces`.
- **Viewport Sync:** Selecting a member in 3D injects its ID, section, internal forces, and D/C ratio into chat context.

## 2. Target Monorepo Layout
```text
sap-cloud/
  ARCHITECTURE.md
  PROGRESS.md
  HANDOFF.md
  docker-compose.yml
  backend/        # FastAPI + FEA Solver Kernel + .s2k + Code Design + AI Agent
  frontend/       # Next.js + Three.js 3D Viewport + Tables + AI Chatbot
  shared/         # Shared JSON Schemas / OpenAPI contracts
  tests/
    benchmarks/   # Closed-form analytical verification benchmarks (<1% tolerance)
```

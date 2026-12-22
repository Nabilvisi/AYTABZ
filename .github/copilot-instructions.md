# GitHub Copilot Coding Agent Instructions (`Nabilvisi/AYTABZ`)

## Repository Layout
- `rea/` — Extracted REA (Reverse Engineer Anything) monorepo. Keep intact; do not mix `sap-cloud/` code into `rea/`.
- `reverseengineeranything/` — Extracted earlier/companion REA repository. Keep intact.
- `sap-cloud/` — Primary workspace for the clean-room, cloud-native **Structural Analysis & AI Design Studio** (SAP2000-compatible `.s2k` interoperability + FEA solver + 3D WebGL UI + AI design chatbot).

## Clean-Room & Legal Boundaries
- Follow `rea/DISCLAIMER.md`: never include proprietary CSI SAP2000 binaries, DLLs, assets, or DRM/licensing circumvention code.
- Build 100% clean-room code using open-source libraries (`openseespy`, `PyNiteFEA`, `numpy`, `scipy`, `fastapi`, `next`, `three`, `@react-three/fiber`) and published engineering standards (Direct Stiffness Method, AISC 360, ACI 318, ASCE 7, Eurocodes).
- Maintain `.s2k` ASCII table interoperability and clean OAPI-style JSON/Python contracts.

## Engineering Standards
- **Units:** Store all internal structural model data in canonical SI (`N, m, kg, s, K`). Convert on I/O only through the dedicated unit conversion module.
- **Correctness first:** Every solver feature and code check must have unit tests and analytical verification benchmarks (`sap-cloud/tests/benchmarks/`) asserting < 1% error against closed-form solutions.
- **AI Safety:** The AI chatbot / prompt-to-design generator must NEVER fabricate structural forces, reactions, or D/C ratios. It must compile structured JSON schemas into deterministic models, invoke the real FEA solver/code-check tools, and cite verified results.
- **Small increments:** Implement one checklist item or cohesive sub-task at a time and keep all tests passing.

## Continuity & Antigravity Handoff Protocol (MANDATORY)
Work in this repo alternates between GitHub Copilot Coding Agent and Antigravity Cloud. Before finishing ANY commit or PR:
1. Read `sap-cloud/ARCHITECTURE.md`, `sap-cloud/PROGRESS.md`, and `sap-cloud/HANDOFF.md`.
2. Update `sap-cloud/PROGRESS.md` checkboxes (`[x]`) for completed tasks.
3. Update `sap-cloud/HANDOFF.md` with:
   - Current milestone & completed task IDs
   - Active branch / PR and test verification results (exact commands run and pass/fail counts)
   - Exact next unchecked task ID to execute
   - Open issues, design notes, or setup caveats

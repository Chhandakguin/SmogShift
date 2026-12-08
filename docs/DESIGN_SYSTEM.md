# SmogShift Design System & UX Specification (`docs/DESIGN_SYSTEM.md`)

- **Document:** `docs/DESIGN_SYSTEM.md` (Version 1.0)
- **Status:** `pending_review` (Preliminary — awaiting approved Google Stitch designs and human approval)
- **Master Specification:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md`
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Sections 22, 42, 55
- **Relevant Decision / Constraint Identifiers:** D79, D80, D83, H32, REL01–REL03, REL06–REL08

---

## 1. Status & Visual Design Boundary

- **Preliminary Status:** This document captures only approved product screens, user journeys, state requirements, accessibility rules, and frontend technology choices from V5.0.
- **Pending Google Stitch Exploration:** Final visual design decisions—including color palettes, typography, spacing scales, exact layouts, and branding—are **pending Google Stitch exploration and explicit human approval**.

---

## 2. Approved Frontend Technology Stack

| Layer | Approved Technology |
|---|---|
| Core SPA | `React`, `TypeScript`, `Vite` |
| Styling & Components | `Tailwind CSS`, `shadcn/ui`, `Lucide React`, `Motion` |
| Data Visualization | `Plotly.js` / `react-plotly.js` |
| Server State & Tables | `TanStack Query`, `TanStack Table` |
| Routing, Forms & Notifications | `React Router`, `React Hook Form`, `Zod`, `Sonner` |

*Explicitly excluded initially:* `Redux` and `Next.js` (server-state management suffices for this dashboard).

---

## 3. Approved Product Screens (10 Pages)

1. **Command Centre:** Forecast, alerts, readiness, and latest validated results.
2. **Workforce:** CSV/XLSX upload, heading mapping, human confirmation, skills, availability, and pay.
3. **Work Backlog:** Seven-day ready tasks, dependencies, and remaining demand.
4. **Air Intelligence:** Location, forecast, scenarios, provenance, and freshness.
5. **RegulaGuard:** Official documents, rules, pending review, and exclusions.
6. **ShiftOpt:** Settings, queued/running/partial states, schedule timeline, and alternatives.
7. **WageShield:** Earnings, loss distribution, owed pay, employer costs, and ledger.
8. **What-if Planner:** Bottleneck suggestions, confirmed interventions, and results.
9. **GenAI Copilot:** Grounded questions, explanations, and controlled actions.
10. **Audit and Reports:** Snapshot versions, solver status, validation, approval, and export.

---

## 4. Approved User Journeys

- **7-Step Onboarding Flow (Section 22):**
  1. Choose industry/worksite.
  2. Import workforce (CSV/XLSX or manual entry; downloadable templates).
  3. Import tasks.
  4. Confirm pay, availability, skills, and provenance (deterministic + fuzzy + optional GenAI heading mapping, followed by human edit/confirmation).
  5. Fetch forecasts and verified regulation.
  6. Review readiness.
  7. Generate plans.
- **Core Operational Journey (Section 56 / 69):**
  Upload CSV/XLSX -> verify mappings -> load forecast and rules -> submit optimization job -> compare validated schedules -> inspect WageShield and What-if Planner -> attempt/execute approval (with invalid/stale approval blocked).

---

## 5. Data Visualization & Custom Component Requirements

- **Worker Gantt / Timeline:** Must include `rest`, `wait`, `travel`, and `off duty` states alongside active work.
- **Pollution Scenario Chart:** Visualizes environmental forecasts and generated scenarios.
- **Sampled Exposure–Livelihood Frontier:** Displays Pareto-filtered candidate plans.
- **Constraint Violation Inspector:** Displays explicit violation IDs and deterministic explanations.
- **Financial Comparison:** Compares earnings, loss distribution, owed pay, and employer costs.
- **Regulatory Source Viewer:** Displays official documents, extracted clauses, and verification status.

---

## 6. Required System States & Operational Indicators

- **Mandatory UI States:** Every data-driven view must implement **loading**, **empty**, **error**, **stale-data**, and **partial-result** states.
- **No Fake Placeholders:** Do not display fake placeholder metrics in the actual product.
- **Simulation & Operational Mode Indicators:** Display explicit simulation vs. operational status, data coverage, data freshness, and solver statuses (`OPTIMAL`, `FEASIBLE`, `INFEASIBLE`, `UNKNOWN`, `MODEL_INVALID`).
- **Role-Based UI Controls:** UI actions (e.g., approval, regulatory verification) must reflect user roles and be backed by server-side API authorization.

---

## 7. Responsive Behavior & Accessibility Requirements

- **Responsive Layouts:** Must support responsive layouts across desktop and smaller viewports (verified via `Lighthouse` and `Playwright`).
- **Accessibility:**
  - Full keyboard access.
  - Readable labels and clear unknown-coverage indicators.
  - Purposeful animations (`Motion`) that clarify transitions without slowing critical interactions, and **respect reduced-motion preferences**.

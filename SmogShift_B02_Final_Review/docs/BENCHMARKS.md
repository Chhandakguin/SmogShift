# SmogShift Benchmark & Evaluation Specification (V1.0)

- **Document:** `docs/BENCHMARKS.md` (V1.0)
- **Status:** `approved_for_implementation_reference`
- **Master Specification:** `docs/SmogShift_Cumulative_Design_Record_V5.0.md`
- **Verified Source SHA-256:** `9CD2A32678FA7EA544190697506B31A33D77CB4D3EF4D16EEA6CDE33DC953976`
- **Relevant Source Sections:** Phase 5 (Sections 58–74)
- **Relevant Decision/Constraint Identifiers:** RH01–RH06, B0–B4, AB01–AB07, V01, D106

---

## 1. Approved Research Hypotheses (`RH01–RH06`)
- **RH01:** Every delivered schedule satisfies encoded mandatory constraints.
- **RH02:** Robust CP-SAT reduces worst-case estimated occupational exposure at comparable planning targets.
- **RH03:** Genuine work backlog improves paid-work and baseline earnings preservation.
- **RH04:** Fairness refinement reduces disproportionate individual exposure and income loss without degrading protected outcomes.
- **RH05:** One configurable engine supports six sectors.
- **RH06:** The application produces useful validated results within practical computational budgets.

*(Note: Negative findings are valid research outcomes. Simulation alone does not establish clinical safety, avoided illness, or commercial ROI.)*

---

## 2. Comparator Algorithms & Experiment Tracks

### Comparators (`B0–B4`)
- **B0 — Conventional Fixed Schedule:** Original reference (flags illegal/invalid assignments as diagnostic only) plus a compliant suspension-only version for feasible numerical comparison.
- **B1 — Greedy Pollution-Aware Scheduler:** Credible local heuristic ranking ready tasks by priority, deadlines, prerequisites, qualification scarcity, and lowest feasible nominal exposure.
- **B2 — Deterministic CP-SAT:** Identical mandatory model and target hierarchy, optimizing base forecast only.
- **B3 — Robust CP-SAT:** Shared schedule across scenarios, minimizing worst-case exposure with fairness, finance, and operational refinements.
- **B4 — Exposure-Only CP-SAT:** Research comparator illustrating limitations of exposure-only objectives (may produce little or no work if work floors are absent; not an operational policy).

### Controlled Experiment Tracks
- **Track A (Controlled Algorithm Comparison):** Match critical task requirements, legitimate work coverage, capped baseline earnings targets, environmental assessment scope, resource inputs, and evaluation scenarios.
  - *Hypothetical example:* Greedy / Deterministic / Robust at 120 paid-work hours, ₹10,800 retained earnings, and 80% task coverage yielding exposure proxies 1000 / 850 / 720.
- **Track B (Complete Product Value):** Compare conventional compliant workflow against SmogShift with authorized backlog, intervention suggestions, and reassessment. Explicitly report changed resources, costs, and assumptions.

---

## 3. Ablation Experiments (`AB01–AB07`)
- **AB01:** Remove robust scenarios in objective (measure held-out exposure and nominal premium).
- **AB02:** Remove 7-day approved backlog access (measure work, earnings, terminal quantities, costs).
- **AB03:** Remove cumulative exposure fairness refinement.
- **AB04:** Remove individual income fairness refinement.
- **AB05:** Remove counterfactual suggestions.
- **AB06:** Remove greedy solution hints.
- **AB07:** Remove sparse assignment preprocessing (dense variables constrained to zero; equivalent feasible space).

---

## 4. Dataset Tiers, Fixtures & Provenance
- **Tier A — Exact Fixtures:** 2–4 workers, 2–4 tasks, 4–8 slots, 2–3 scenarios (12 fixtures) for hand calculations and exhaustive enumeration.
- **Tier B — Six Industries (18 half-hour slots):**
  - Construction (20 workers, 15 tasks), Agriculture (12, 10), Delivery (10, 12), Municipal services (15, 12), Security (8, 8), Industrial operations (15, 15).
- **Tier C — Scalability:** 5 to 100 workers, 5 to 50 tasks (Small 5×5, Medium 10×10, Standard 20×15, Large 50×30, Stress 100×50).
- **Historical Ambient Sources:** XKDR / CPCB historical ambient observations (station-level, not occupational measurements), Open-Meteo / CAMS regional forecasts, PLFS-informed wage assumptions, verified historical regulations, and synthetic seeded fixtures. Record licenses, attribution, acquisition dates, units, and missingness.

---

## 5. Scenario Protocol, Robustness & Hindsight Regret
- **Optimization Scenarios:** `S01` base, `S02` earlier peak, `S03` delayed peak, `S04` temporary spike, `S05` persistent elevated pollution.
- **Held-Out Evaluation:** Distinct `HOLDOUT_` namespace (unseen double peak, afternoon deterioration, rapid improvement, historical observed trajectory). Never expose held-out trajectories to target selection, tuning, or solver hints.
- **Price of Robustness:**
  $$RP = 100 \frac{E_{\text{rob}}^{\text{base}} - E_{\text{det}}^{\text{base}}}{E_{\text{det}}^{\text{base}}}, \qquad WI = 100 \frac{E_{\text{det}}^{\text{worst}} - E_{\text{rob}}^{\text{worst}}}{E_{\text{det}}^{\text{worst}}}$$
  - *Hypothetical example:* Deterministic vs. Robust (Base 170 vs. 220; Spike 390 vs. 250; Persistent 390 vs. 380) $\implies RP = 29.41\%$, $WI = 2.56\%$.
- **Secondary Hindsight Regret:**
  $$\text{Regret}_s = E_s(x_{\text{planned}}) - E_s(x_s^*)$$
  where $x_s^*$ is the hindsight optimum on realized trajectory $s$.

---

## 6. Seven-Day Sequential Simulation & Terminal Backlog
- Run 7 sequential simulated days with identical initial workforce, task backlog, arrival/availability events, and realized environment.
- Freeze verified simulated completed work daily, update remaining task quantities/deadlines, rolling 7-day exposure history (no zero-fill for unknown warm-up), and simulated execution ledger.
- Account for **terminal backlog** at Day 7 (unique completed quantities, remaining/overdue work, unresolved costs beyond horizon) to avoid double-counting.

---

## 7. Metrics, Performance Targets & Frozen Protocol

### Engineering Performance Targets (Not Yet Measured)
- Cached ordinary API p95: `< 300 ms`; Job acknowledgement p95: `< 1 s`.
- 5-worker optimization: `< 5 s`; 10-worker: `< 15 s`; 20-worker: `< 30 s`.
- Delivered invalid schedules: `0` in executed tests.
- Optimality gap reporting: $Gap_{\text{abs}} = U - L$, $Gap_{\text{rel}} = 100 \frac{U - L}{\max(1, |U|)}$.

### Frozen Protocol & Reproducibility
- Freeze manifests before final evaluation: dataset IDs/hashes, scenario/split IDs, algorithm versions, time budgets, target tuples, seeds, hardware/OS, metric definitions, rounding rules, and status handling.
- Persist all runs (including failures, `INFEASIBLE`, `UNKNOWN`, `MODEL_INVALID`, and negative findings) as structured JSON/CSV/logs.

### Benchmark Limitations
- Synthetic fixtures and simulations are not field validation, clinical safety proof, or empirical forecast-error calibration (unless matched forecast/observation archives are verified).

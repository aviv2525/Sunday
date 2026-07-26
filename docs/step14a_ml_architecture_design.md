# Step 14A — Machine Learning Recommendation Engine: Technical Design

**Status:** Design only. No implementation code. Waiting for approval before Step 14B.

**Scope:** Design the ML engine that will eventually replace the deterministic Planning Engine (`weekly_scheduling_service.py`), while explaining how it integrates with and coexists alongside the existing deterministic system (`virtual_shift_service.py`, `weekly_scheduling_service.py`, `virtual_shift_simulation_service.py`) during migration.

---

## 0. Grounding: what already exists

Before proposing anything new, here is what the deterministic system already does, since the ML design is a *replacement for one specific piece* of it, not a rewrite:

| Component | What it does today |
|---|---|
| `twin_scoring.py` | Questionnaire → 8 category scores → weighted overall Digital Twin score. Operational blending (`blend_score`, `compute_operational_weight`) shifts each category from questionnaire-baseline toward observed shift performance as real shifts accumulate, capped at 70% operational influence. |
| `virtual_shift_service.py` | Single-shift team recommendation: eligibility filter → brute-force combination search → deterministic weighted scoring (`COMBINATION_WEIGHTS`) → chemistry percentile lookup → branch/shift historical sales stats. |
| `weekly_scheduling_service.py` | Full 7-day schedule: greedy per-slot assignment (rank → pick → repeat) across 3 objectives (balance/sales/risk), with a fairness penalty. Reuses the same scoring formulas as the single-shift engine. |
| `virtual_shift_simulation_service.py` | Evaluates an *already-built* schedule (from any source) against current Twin data: team performance, chemistry, staffing coverage, burnout risk, overall simulation score. |

**Key existing data sources** (all real, no synthetic data anywhere in this project):
- `Employees` / `DigitalTwins` (DynamoDB) — 72 active employee records post-cleanup, each with 8 category scores.
- `shifts.csv` — 3,328 rows / 976 distinct historical shifts, **2026-05-18 to 2026-07-17** (~9 weeks), which employee worked which shift.
- `sales.csv` — 6,227 rows, joined to shifts by `shift_id`, real transaction-level sales/profit.
- `daily_branch_cash.csv` — 488 branch-days, **4.3% real cash-issue rate**.
- `ShiftPerformance` (DynamoDB) — only **3 real rows** today; this is the live table fed by the weekly-performance-import feature, and it is still very sparse because that feature is new and not yet in regular use. The historical CSV dump is, for now, the only source of volume.

This last point drives several downstream decisions below.

---

## 1. What the ML model should predict

**Recommendation: replace the per-shift *scoring* function, not the whole engine.**

The deterministic engine already separates two concerns:
1. **Search/assignment** — which combinations of eligible employees to consider, and the greedy pick-with-fairness-penalty loop (`_assign_shift`, `_build_schedule`).
2. **Scoring** — given a candidate team for a shift, what its predicted sales, predicted risk, and quality score are (`_build_shift`'s per-shift metrics, `_score_combination`).

The ML model targets **(2) only**, in v1:

**Primary prediction target: Shift Outcome Prediction**
Given `(branch_id, date/weekday, shift_type, assigned employee set)`, predict:
- `predicted_sales_ils` (regression)
- `predicted_gross_profit_ils` (regression, or equivalently a learned margin)
- `cash_issue_risk` (binary classification / probability)

This directly replaces:
- `_branch_shift_type_stats()`-based `predicted_sales_ils` (currently: branch/shift-type historical average × hours × headcount × a hand-tuned sales-readiness multiplier)
- The `operational_risk` formula (currently: `100 - (0.5×reliability + 0.3×confidence×100 + 0.2×teamwork)`)

**Explicitly out of scope for v1** (documented as future work, not silently ignored):
- Predicting an entire schedule end-to-end (see §14, rejected as an approach for now).
- Predicting customer-service outcomes — there is no real CSAT/customer-facing outcome data anywhere in the project; fabricating one would violate this project's entire data-grounding discipline.
- Predicting employee turnover/burnout incidents — no real turnover-event labels exist yet.

---

## 2. Training labels

All labels come from the **existing real historical data**, joined exactly the way `business_analysis_tools.py` already joins it — no new data collection required to start:

| Label | Source | Computation |
|---|---|---|
| `actual_sales_ils` | `sales.csv` | `sum(total_sales_ils)` grouped by `shift_id` |
| `actual_gross_profit_ils` | `sales.csv` | `sum(gross_profit_ils)` grouped by `shift_id` |
| `actual_sales_per_hour` | `sales.csv` + `shifts.csv` | `actual_sales_ils / total hours_worked` for that shift (this mirrors the deterministic engine's own normalization and is likely the more stable regression target, since it already controls for headcount/hours) |
| `cash_issue` | `daily_branch_cash.csv` | boolean, joined by `(branch_id, date)` |

**Labeling caveat (documented limitation, not hidden):** `cash_issue` is a **branch-day** level fact, not per-shift — both the Morning and Evening shift on a day with a cash issue get the same label, even though only one of them may be responsible. This is real noise in the classification target, not a bug to "fix" by inventing a per-shift attribution that doesn't exist in the data.

---

## 3. Input features

**Shift context:**
- `branch_id` (8 branches — categorical/embedding or target-encoded)
- `weekday` (7)
- `shift_type` (Morning/Evening)
- assigned headcount

**Team composition (aggregated over the assigned employees for that shift):**
- mean, min, max of each Digital Twin category: `sales_readiness_score`, `customer_service_score`, `reliability_score`, `teamwork_score`, `availability_score`, `profile_confidence`, `overall_twin_score`
- mean `tenure_months`
- role mix (count of each role present: Branch Manager / Shift Manager / Senior Sales Associate / Sales Associate / Cashier / Visual Merchandiser)
- chemistry: mean pairwise chemistry percentile, **and** min pairwise chemistry ("weakest link" signal) — both computed via the existing `calculate_employee_chemistry`/`_chemistry_percentile_lookup`, reused as a feature rather than reimplemented
- trailing individual performance: each employee's own rolling average `sales_per_hour` and `cash_issue` rate **as of before the target shift** (see leakage note below), aggregated to the team level

**Explicitly excluded from features:** `gender`, `age` — present in `Employees` but must never be model inputs (see §15, fairness).

---

## 4. Feature engineering

The single most important engineering rule here, stated up front: **every feature must be computable using only information available *before* the shift it's predicting.** Two specific leakage risks exist in this project's data and must be actively engineered around:

1. **Trailing stats, not full-history stats.** An employee's "rolling average sales_per_hour" feature for shift *N* must be computed only from shifts *before* shift *N*, not the employee's entire history (which would leak the future into the past during training).

2. **Point-in-time Digital Twin reconstruction.** This is the more subtle one. The *current* `DigitalTwins` table reflects each employee's score *today*, after months of operational blending. Using today's twin score as a feature for a shift that happened in May would leak information from June/July into a May prediction. The correct fix — fully computable from existing deterministic code, not fabricated — is to **reconstruct each employee's twin score as of each historical shift's date**, by re-running `twin_scoring.compute_observed_category_scores()` / `blend_score()` using only the shift history available up to that date. This is more engineering work than "just use the current twins table," but it is the only approach that doesn't quietly leak information and doesn't require inventing anything not already in the data.

Other engineering choices:
- Branch is included as a categorical feature/embedding rather than training 8 separate per-branch models (some branches have too few historical shifts for a standalone model — see §15).
- Time-based train/validation split (chronological holdout, e.g. last ~15% of the 9-week window), not random shuffling — matches the real deployment scenario of predicting forward in time.

---

## 5. Required datasets

| Dataset | Role | Status |
|---|---|---|
| `shifts.csv` | who worked which shift | exists, real, 3,328 rows |
| `sales.csv` | outcome labels | exists, real, 6,227 rows |
| `daily_branch_cash.csv` | risk label | exists, real, 488 rows |
| `Employees` | static features (role, tenure, branch) | exists, DynamoDB, 72 rows |
| `DigitalTwins` (+ reconstructed point-in-time versions) | team-quality features | exists for *current* state; **point-in-time reconstruction is new engineering work**, not a new dataset |
| `WeeklyShiftSubmissions` / `ShiftSubmissionBatches` | availability context | exists, but only relevant once a *future* version predicts across the full availability-constrained assignment problem, not the v1 per-shift-outcome scope |

No new data collection is required to start. The only new *artifact* is the point-in-time twin reconstruction, which is a deterministic transformation of existing data.

---

## 6. Training pipeline

1. **Extract** — pull `shifts.csv`/`sales.csv`/`daily_branch_cash.csv`, `Employees`, `DigitalTwins`.
2. **Reconstruct** point-in-time team features per historical shift (§4).
3. **Join** into one training row per historical shift (976 rows at current data volume — see §15 on sample size).
4. **Split** chronologically (train on the earlier portion, validate on the latest ~15% by date) — never a random split.
5. **Train candidates** (see §6.1) and compare against a deterministic-formula baseline computed on the *same* holdout rows.
6. **Select** the best model by validation metric (§7), tagged with a version identifier (§9).

### 6.1 Recommended model family

**Gradient-boosted trees** (e.g., LightGBM/XGBoost) for both the regression targets and the classification target.

Why: the data is tabular, heterogeneous (categorical + numeric), and modest in size (~976 labeled shifts today). GBTs are the standard, well-understood choice at this scale — fast to train, fast enough at inference to fit inside a synchronous Flask request, and they expose feature importances, which matters for a business tool where a manager or the Owner role needs to trust *why* a recommendation was made.

**Always keep a linear/ridge regression as an explicit baseline**, not just a GBT vs. nothing comparison. If linear regression is statistically indistinguishable from GBT on this data, that's a meaningful finding — it means the relationships in this dataset are close to additive, and the simpler, more interpretable model should probably ship instead.

**A lighter-weight stepping stone worth calling out explicitly:** rather than jumping straight to GBT, an intermediate v0.5 would be to **fit the existing `COMBINATION_WEIGHTS` constants via regression** instead of hand-tuning them — same formula shape the deterministic engine already uses, just with data-derived weights instead of authored ones. This is a much smaller, more auditable change and a reasonable first milestone before committing to a full model swap.

---

## 7. Evaluation metrics

**Regression (`predicted_sales_ils` / `sales_per_hour`):**
- MAE, RMSE, R² on the chronological holdout.
- **Must be compared directly against the existing deterministic formula's own error on the same holdout rows.** The ML model only replaces the deterministic one if it demonstrably beats it — otherwise the deterministic formula wins on simplicity and explainability, and that is a valid, acceptable outcome of this evaluation, not a failure of the exercise.

**Classification (`cash_issue_risk`):**
- Precision/Recall/F1 and **PR-AUC, not accuracy** — the real base rate is 4.3%, so a model that always predicts "no issue" would score 95.7% accuracy while being useless. Calibration (predicted probability vs. observed frequency) matters more than a single threshold metric here.

**Business-level backtest (with an explicit limitation):**
For held-out historical shifts, compare what the ML-based scorer *would have recommended* vs. what actually happened vs. what the deterministic engine *would have* recommended. This is **inherently limited** — we only know the actual outcome for the team that *actually* worked the shift, not for alternative teams the model might prefer instead. True validation of "would this recommendation have been better" requires live A/B rollout or the actual-vs-predicted feedback loop that Step 13 already flagged as future work. Backtesting here validates *prediction accuracy*, not *recommendation quality* — an important distinction to keep honest in any results write-up.

**Fairness check:** confirm the model's predictions don't vary systematically by `gender`/`age` even though these are excluded as direct inputs — audit for indirect proxies (e.g., tenure correlating with age).

---

## 8. Inference pipeline

- The Planning Engine computes scores synchronously inside a Flask request (`weekly_scheduling_service.generate_schedules`). Any ML replacement must fit the same synchronous, sub-second-per-request budget. GBT inference is typically sub-millisecond per prediction, which comfortably fits — this is one more reason GBT is preferred over heavier model families for v1.
- The trained model artifact is **loaded once at process start** (or lazily cached on first use) and reused across requests — the same caching pattern already used for `staffing_requirements.json`/`scheduling_constraints.json` module-level caches, not reloaded from disk per request.
- **Feature computation must be a single shared function used by both the training pipeline and the inference path.** Training/serving skew — where the offline feature logic subtly differs from the online version — is one of the most common real-world ML production bugs, and this project's existing pattern of centralizing formulas (`COMBINATION_WEIGHTS`, chemistry lookup) in one importable place makes this straightforward to get right.
- At inference time (unlike training), the team's Digital Twin features are simply the **current** twin scores — there is no leakage concern going forward, only when reconstructing historical training rows.

---

## 9. Model versioning

- Every trained model gets an explicit version string, e.g. `shift_outcome_v1_2026-08-01` — the same philosophy already used throughout this project for `engine_version`, `twin_version`, and `questionnaire_version`.
- Every generated schedule and simulation record gets a new `scoring_model_version` field (e.g., `"deterministic_v1"` or `"shift_outcome_v1_2026-08-01"`), so a schedule generated last month stays fully explainable even after a newer model is deployed — the same "frozen at generation time" principle Step 12 already established for Twin snapshots.
- The deterministic formula is itself registered as a permanent, always-available version (`"deterministic_v1"`) — never removed, always the fallback.

---

## 10. Retraining strategy

Given current data reality — only 3 real rows in the live `ShiftPerformance` table, with the bulk of trainable volume still coming from the static historical CSV dump — retraining cannot yet be a frequent, automatic process. Proposed triggers, in order of maturity:

1. **Initial training: a one-time batch job** against the historical CSV data (976 labeled shifts). This is the only viable starting point today.
2. **Volume-triggered retraining**: once the weekly-performance-import feature is in regular real use and `ShiftPerformance` accumulates meaningfully (e.g., +200 new real labeled shifts since the last training run).
3. **Drift-triggered retraining**: comparing live predictions against actual outcomes once that feedback loop exists (Step 13's flagged future work) — not available yet, listed here as the target end-state, not a near-term capability.

This is an explicit, load-bearing dependency: **steps 2 and 3 both depend on functionality this project doesn't have yet.** The design should not pretend otherwise.

---

## 11. Integration with the existing Planning Engine

Introduce a **pluggable scoring backend** inside `weekly_scheduling_service.py` — a small interface with two implementations:
- `DeterministicScorer` — wraps today's `_compute_shift_metrics`-equivalent formulas, unchanged.
- `MLScorer` — computes the same feature set, loads the model, returns predictions in the *same shape* the deterministic scorer already returns (`team_score`, `chemistry_score`, `reliability_score`, `sales_readiness_score` equivalents).

Everything else in the engine — eligibility filtering, the greedy assignment loop, the fairness penalty, staffing config, CSV export, the Simulator — is **untouched**. Only the scoring function is swapped, selected via a config value (the same pattern already used for `staffing_requirements.json`/`scheduling_constraints.json`). This is a strategy-pattern substitution, not a rewrite, and it's the reason §1 recommends this narrow scope in the first place: the seam already exists in the code today.

---

## 12. Coexistence during migration

Three phases, each fully reversible, mirroring how every other "old vs. new" transition in this project has been handled (Step 7's `410 Gone` on the old add-employee endpoint rather than deletion; Step 12 keeping the legacy single-shift tool alongside the new weekly engine):

1. **Shadow mode** — the ML model runs alongside the deterministic engine on every real request; its predictions are logged but never used to make an actual decision. Zero user-facing risk, pure data collection for validation.
2. **Opt-in** — a manager can explicitly request an "ML Recommended" schedule alternative alongside the existing Best Overall Balance / Highest Sales Potential / Lowest Operational Risk objectives. Deterministic remains the default.
3. **Default with fallback** — ML becomes the default scorer only once shadow-mode data shows it reliably outperforms the deterministic formula (§7). The deterministic scorer remains permanently available and is **automatically used if the model fails to load, times out, or produces an out-of-range/invalid prediction** — the system must never let a broken model silently break scheduling.

---

## 13. Why this approach is appropriate

- Every input is real, already-collected data — consistent with this project's entire engineering discipline so far (no synthetic labels, no fabricated features).
- The prediction target (shift-level outcome) is a well-posed supervised-learning problem, unlike "generate the optimal schedule," which is a combinatorial search problem ML is poorly suited to attack end-to-end at this data volume.
- Gradient-boosted trees match the actual scale of the data (~976 labeled shifts) — enough to learn real patterns, small enough that a deep model would be overkill and likely to overfit or add unjustifiable opacity.
- The integration seam (scoring function vs. search/assignment) already exists in the current code, making this a genuinely incremental, low-blast-radius change rather than a rewrite.

---

## 14. Alternatives considered and rejected

| Alternative | Why rejected (for v1) |
|---|---|
| **Deep learning / neural nets** | ~976 labeled rows is too small to benefit over GBT; adds opacity and infra complexity with no expected accuracy gain at this scale. |
| **Reinforcement learning** (learn a scheduling *policy* directly) | No real reward-feedback loop exists yet (actual-vs-predicted comparison is still future work). RL is sample-inefficient and hard to debug/explain; revisit only after that feedback loop and much more live data exist. |
| **Learned chemistry embeddings** (matrix factorization over employee pairs, replacing the hand-engineered chemistry formula) | Many employee pairs have few or no shared shifts; the current deterministic formula's explicit "50 = neutral, no history" fallback handles this sparsity more gracefully than an embedding model would without careful regularization. Worth revisiting as a v2 feature-engineering improvement, not a v1 core replacement. |
| **End-to-end schedule generation model** (predict the whole weekly schedule directly) | No historical dataset of "optimal schedules" exists — only "the schedule that happened," which is not the same as "the best schedule." This makes it an unsupervised/RL-flavored problem with no clean labels, far riskier than the narrow per-shift-outcome scoring replacement proposed here. |
| **Regression-fitted `COMBINATION_WEIGHTS`** (learn better weights for the existing formula shape) | *Not rejected* — recommended as a v0.5 stepping stone (§6.1), smaller and more auditable than a full model swap. |

---

## 15. Expected limitations

- **Point-in-time Twin leakage risk**: mitigated via historical reconstruction (§4), but this adds real pipeline complexity and is easy to get subtly wrong if not carefully tested.
- **Data volume**: 976 labeled historical shifts is workable for GBT but not large; per-branch slices (8 branches) may be too thin for reliable branch-specific patterns — mitigated by treating branch as a feature within one global model rather than training 8 separate models.
- **Sparse live operational data**: only 3 real rows in `ShiftPerformance` today — meaningful retraining cadence depends on the weekly-performance-import feature seeing real adoption, which is outside this design's control.
- **Noisy risk label**: `cash_issue` is branch-day level, not per-shift — some label noise is unavoidable given the data as it exists.
- **No live feedback loop yet**: real-world accuracy can only be validated via historical backtesting until the actual-vs-predicted comparison (Step 13's flagged future work) is built; backtesting validates prediction accuracy, not recommendation quality (§7).
- **Fairness risk**: `gender`/`age` must be excluded from features and audited for indirect proxies; this must be an active, ongoing check, not a one-time box to tick.
- **Chemistry feature carries forward the deterministic version's own limitations** (sparse pair history, no genuine peer-review/collaboration signal anywhere in the data model) — an ML model built on top of this feature inherits that ceiling rather than fixing it.

---

## Summary: what happens in Step 14B (if approved)

1. Build the point-in-time feature-reconstruction pipeline (the one genuinely new piece of engineering).
2. Train and evaluate GBT + linear baseline on the 976-shift historical dataset, holding out the most recent ~15% chronologically.
3. Report whether ML beats the deterministic formula on the holdout — and ship nothing if it doesn't.
4. If it does: implement the pluggable scoring backend, deploy in shadow mode only, and revisit opt-in/default rollout after real shadow-mode data accumulates.

No code is written until this design is approved.

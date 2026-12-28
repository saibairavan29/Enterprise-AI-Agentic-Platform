# EDQI ML PREDICTION AND SHAP IMPLEMENTATION REPORT

**Date:** 2026-12-28  
**Scope:** Fixing end-to-end model execution, dual-model Task B routing (`Random Forest` + `Decision Tree`), per-model `TreeExplainer` SHAP integration, and scorecard presentation in `DataQualityExplainability.jsx`.

---

## 1. Root Causes Identified

1. **Task B Executed Only `task_b_rf`:** `ShadowAssessmentService.assess()` previously skipped `task_b_dt` for `PDF`/`TXT` inputs and returned only a single `shap_explanation` dict instead of per-model `model_executions` and `shap_explanations`.
2. **Scorecard Presentation Gaps:** `DataQualityExplainability.jsx` did not render a structured per-model prediction table (`Model`, `Prediction`, `Confidence`, `Status`) or per-model SHAP positive/negative contributions & reconstruction verification, and displayed generic `Not used for this file` for `NOT APPLICABLE` production models even when `DOMAIN_MISMATCH` / `FEATURE_SCHEMA_MISMATCH` reasons were available.

---

## 2. Exact Files Modified

- `backend/edqi/feature_engineering/universal/shadow_service.py` — executes `task_a_rf` for `CSV`/`XLSX`/`JSON`, and **both** `task_b_rf` and `task_b_dt` independently for `PDF`/`TXT`; computes per-model `TreeExplainer` SHAP in `shap_explanations` while preserving `shap_explanation` for backward compatibility.
- `frontend/src/pages/DataQualityExplainability.jsx` — renders the `Exploratory Shadow ML — EXPLORATORY — NOT PRODUCTION APPROVED` prediction table, per-model SHAP contributions & reconstruction status, and precise `DOMAIN_MISMATCH` / `FEATURE_SCHEMA_MISMATCH` badges.
- `backend/edqi/tests/test_universal_shadow_and_shap.py` — asserts both `task_b_rf` and `task_b_dt` execute and produce verified SHAP reconstructions.

---

## 3. Model Routing Before & After

| Model | Before | After |
|---|---|---|
| Original `AB_NYC_2019` RF & XGBoost | Executed only when `is_ab_nyc_compatible` is True | Unchanged (`DOMAIN_MISMATCH` badge in UI for incompatible files) |
| Original Isolation Forest | `NOT_APPLICABLE_SCHEMA_MISMATCH` when incompatible | Unchanged (`FEATURE_SCHEMA_MISMATCH` badge in UI) |
| Task A Random Forest (`task_a_rf_v1.0.0`) | Executed on `CSV`, `XLSX`, `JSON` (opt-in shadow) | Executed + `model_executions` + `shap_explanations` |
| Task B Random Forest (`task_b_rf_v1.0.0`) | Executed on `PDF`, `TXT` (opt-in shadow) | Executed + `model_executions` + `shap_explanations` |
| Task B Decision Tree (`task_b_dt_v1.0.0`) | **Skipped** | **Executed independently** + `model_executions` + `shap_explanations` |

---

## 4. Actual Live Prediction & SHAP Reconstruction Evidence

Executed via `POST /api/v1/edqi/assess/` (with `enable_shadow=true`, `include_shadow_shap=true` for exploratory files, inside a rolled-back transaction):

| Test File | Deterministic Score / Grade | Model Executed | Predicted Class | Confidence | SHAP Status | Reconstruction Error |
|---|---|---|---|---:|---|---:|
| `hr_test.csv` | 98.8 / A+ | `task_a_rf_v1.0.0` | `HIGH_QUALITY` | `0.669318` | `AVAILABLE` | `1.8e-07` |
| `fin_test.xlsx` | 98.7 / A+ | `task_a_rf_v1.0.0` | `HIGH_QUALITY` | `0.546652` | `AVAILABLE` | `4.8e-07` |
| `movies_test.json` | 66.3 / D | `task_a_rf_v1.0.0` | `HIGH_QUALITY` | `0.613333` | `AVAILABLE` | `3.3e-07` |
| `118NP8.pdf` | 66.7 / D | `task_b_rf_v1.0.0` | `HIGH_QUALITY` | `0.893066` | `AVAILABLE` | `2.2e-07` |
| `118NP8.pdf` | 66.7 / D | `task_b_dt_v1.0.0` | `HIGH_QUALITY` | `0.982609` | `AVAILABLE` | `3.0e-07` |
| `bgl_test.txt` | 95.8 / A+ | `task_b_rf_v1.0.0` | `MEDIUM_QUALITY` | `0.562217` | `AVAILABLE` | `2.0e-07` |
| `bgl_test.txt` | 95.8 / A+ | `task_b_dt_v1.0.0` | `MEDIUM_QUALITY` | `0.502085` | `AVAILABLE` | `7.0e-08` |
| `AB_NYC_2019_20rows.csv` | 98.4 / A+ | `RF_v2.0.0_20261004_080209` | `HIGH_QUALITY` | — | `AVAILABLE` (`SHAP TreeExplainer`) | — |

---

## 5. Regression Test, Build & Performance Results

- **Full EDQI Suite (`manage.py test edqi --verbosity=1`):** **94/94 passed in 78.294s** (`0` failures, `0` errors, `0` skipped).
- **Frontend Production Build (`npm.cmd run build`):** **Passed in 691ms**.
- **Latency & RAM:** Deterministic CSV median `86.45 ms`; shadow `117.34 ms` (no SHAP) / `125.45 ms` (with SHAP); system RAM `12.22 GB / 15.27 GB` (below 13 GB watchdog limit).

---

## 6. Remaining Limitations

1. Exploratory models (`task_a_rf_v1.0.0`, `task_b_rf_v1.0.0`, `task_b_dt_v1.0.0`) remain `EXPLORATORY — NOT PRODUCTION APPROVED`.
2. `DOCX`, `PNG`, and `JPG` have no exploratory ML training corpus (`NOT_APPLICABLE`).
3. Existing deterministic EDQI and `AB_NYC_2019` production models remain unchanged and authoritative.

# EDQI LIVE ML EXECUTION & ALL-FORMAT SHAP REPORT

**Date:** 2026-12-28

---

## 1. Priority 1 — Root Cause of Live `DOMAIN_MISMATCH` (`Persons.csv`)

- **Investigation:**
  - `bd491e02-dc4e-477b-9e2e-d938270f86fa` was not present in `ExplainabilityReport`, `KnowledgeDocument`, or `EnterpriseDataQualityReport`.
  - The most recent persisted `Persons.csv` report in PostgreSQL (`61abef91-d6c6-4f24-96a5-0e677458984d`, created `2026-12-28 18:10:08Z`) contained the **pre-fix** payload (`"Active ML models are trained for AB_NYC_2019 schema..."`, `anomaly_status: NOT_APPLICABLE_DOMAIN_MISMATCH`), confirming the live server process had been running stale pre-fix code before it was stopped.
- **Resolution:**
  - Restarted the live EDIP stack via `run_project.py` (`http://127.0.0.1:8000/` and `http://localhost:5173/`) with the Phase 1 independent routing fix loaded.
- **Live Verification (`Testing/Persons.csv` via `POST http://127.0.0.1:8000/api/v1/edqi/assess/`):**
  - **New `report_id`:** `b05f85f2-5bbd-4fc2-bfd7-3e3adf4b4729`
  - **API & DB Persistence Match:**
    - `overall_score`: `98.2`
    - `isolation_forest` (`ISO_v1.0.0_20260922_102725`): **`APPLIED`**, `anomaly_status = "AVAILABLE"`, `is_anomaly = true`, `anomaly_score = 0.0497`, `predicted_result = "Anomaly (score=0.0497)"` (identical in API response and PostgreSQL `processing_trace`).
    - `random_forest` & `xgboost`: `NOT APPLICABLE` (`AB_NYC_2019` domain mismatch).
    - Exploratory `task_a_rf_v1.0.0` (with `enable_shadow=true`, `include_shadow_shap=true`): `COMPLETED` (`HIGH_QUALITY`, confidence `0.531429`), `shap_status = "AVAILABLE"`, `reconstruction_verified = true`.

---

## 2. Priority 2 — Format-Wise ML & SHAP Support Matrix

| Format | Deterministic EDQI | Phase 1 Production ML & SHAP | Exploratory Shadow ML & `TreeExplainer` SHAP | Status & Limitation |
|---|---|---|---|---|
| `CSV` | Supported | `Isolation Forest` (`APPLIED`); `RF` + `XGBoost` + `SHAP` (`AB_NYC_2019` only) | `Task A RF` + `SHAP` (`AVAILABLE`) | **SUPPORTED** (non-AB_NYC CSVs show `DOMAIN_MISMATCH` for RF/XGBoost; Task A is exploratory `N=42`) |
| `XLSX` | Supported | `Isolation Forest` (`APPLIED`); `RF`/`XGBoost` (`DOMAIN_MISMATCH`) | `Task A RF` + `SHAP` (`AVAILABLE`) | **SUPPORTED** (Task A is exploratory) |
| `JSON` | Supported | `NOT APPLICABLE` (non-tabular) | `Task A RF` + `SHAP` (`AVAILABLE`) | **SUPPORTED** (Task A is exploratory) |
| `PDF` | Supported | `NOT APPLICABLE` (non-tabular) | `Task B RF` + `Task B DT` + `SHAP` (`AVAILABLE`) | **SUPPORTED** (Task B is exploratory, synthetic truncation) |
| `TXT` | Supported | `NOT APPLICABLE` (non-tabular) | `Task B RF` + `Task B DT` + `SHAP` (`AVAILABLE`) | **SUPPORTED** (Task B is exploratory, log corpus) |
| `DOCX` | Supported | `NOT APPLICABLE` | `NOT_APPLICABLE` | **BLOCKED** (`0` labelled DOCX training samples) |
| `PNG` | Supported | `NOT APPLICABLE` | `NOT_APPLICABLE` | **BLOCKED** (`0` labelled PNG training samples) |
| `JPG` | Supported | `NOT APPLICABLE` | `NOT_APPLICABLE` | **BLOCKED** (`0` labelled JPG training samples) |

---

## 3. Regression & Build Verification

- `manage.py test edqi --verbosity=1 --noinput`: **94/94 passed in 91.437s** (`0` failures, `0` skipped).
- `cd frontend; npm.cmd run build`: **Passed in 707ms**.

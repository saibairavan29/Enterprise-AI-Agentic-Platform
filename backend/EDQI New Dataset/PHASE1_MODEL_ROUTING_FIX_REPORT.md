# PHASE 1 MODEL ROUTING FIX REPORT

**Date:** 2026-12-28  
**Scope:** Independent routing and execution of Phase 1 `Random Forest`, `XGBoost`, and `Isolation Forest` models in EDQI.

---

## 1. Root Cause Identified

1. **Shared `AB_NYC_2019` Gate Blocked `Isolation Forest`:**
   - `RF_v2.0.0_20261004_080209` and `XGB_v2.0.0_20261004_080209` use `trained_models/pipelines/feature_pipeline.joblib` (`10` `AB_NYC_2019` features: `price_log`, `minimum_nights_log`, `number_of_reviews_log`, `reviews_per_month_filled`, `availability_ratio`, `host_listing_density`, `latitude_raw`, `longitude_raw`, `price_to_type_zscore`, `text_length_name`).
   - `ISO_v1.0.0_20260922_102725` (`Isolation Forest`) uses `backend/edqi/ml_engine/artifacts/common/feature_pipeline.joblib` with `10` **generic tabular quality features**: `['missing_fields', 'invalid_fields', 'duplicate_fields', 'record_age', 'quality_score', 'completeness_score', 'validity_score', 'consistency_score', 'uniqueness_score', 'timeliness_score']`.
   - `TrainingRepository.get_models_applicability()` previously rejected all three models together whenever `domain_compatible` (`AB_NYC_2019`) was `False`, AND `AssessDatasetQualityView.post()` never invoked `Isolation Forest` with its 10 generic quality features (nor `XGBoost` when `AB_NYC_2019` was compatible).

---

## 2. Exact Files Modified

- `backend/edqi/ml_engine/repositories/training_repository.py` — decoupled `isolation_forest` from the `AB_NYC_2019` `domain_compatible` gate in `get_models_applicability()`.
- `backend/edqi/ml_engine/services/prediction_service.py` — added `predict_tabular_anomaly()` (using `common/feature_pipeline.joblib` + `ISO_v1.0.0_20260922_102725`) and `predict_ab_nyc_xgboost()` (using `XGB_v2.0.0_20261004_080209`).
- `backend/edqi/explainability/views.py` — wired independent `Isolation Forest` execution for all `tabular` uploads (`Persons.csv`, `AB_NYC_2019.csv`, etc.) and independent `XGBoost` execution for `AB_NYC_2019`-compatible uploads, populating `predicted_result` in `models_applicability`.
- `frontend/src/pages/DataQualityExplainability.jsx` — displays `mObj.predicted_result` in the `AI Analysis Status` card when a model is `APPLIED`.

---

## 3. Actual Live Prediction Evidence (Rolled-Back Transaction)

### A. `Testing/Persons.csv` (`overall_score = 98.2`, `ml_classification_status = NOT_APPLICABLE_DOMAIN_MISMATCH`)
- **Random Forest:** `NOT APPLICABLE` (`Active supervised models (RF/XGBoost) are trained for AB_NYC_2019 schema; not applicable to this dataset.`)
- **XGBoost:** `NOT APPLICABLE` (`Active supervised models (RF/XGBoost) are trained for AB_NYC_2019 schema; not applicable to this dataset.`)
- **Isolation Forest (`ISO_v1.0.0_20260922_102725`):** **`APPLIED`** — `anomaly_status = "AVAILABLE"`, `is_anomaly = true`, `anomaly_score = 0.0497`, `predicted_result = "Anomaly (score=0.0497)"`.

### B. `AB_NYC_2019.csv` (20 rows, `overall_score = 98.4`, `ml_classification_status = AVAILABLE`, `shap_status = AVAILABLE`)
- **Random Forest (`RF_v2.0.0_20261004_080209`):** **`APPLIED`** — `predicted_result = "HIGH_QUALITY (63.8%)"`
- **XGBoost (`XGB_v2.0.0_20261004_080209`):** **`APPLIED`** — `predicted_result = "HIGH_QUALITY (70.5%)"`
- **Isolation Forest (`ISO_v1.0.0_20260922_102725`):** **`APPLIED`** — `anomaly_status = "AVAILABLE"`, `is_anomaly = true`, `anomaly_score = 0.0607`, `predicted_result = "Anomaly (score=0.0607)"`.

---

## 4. Test & Build Results (After Final Edit)

- **Full EDQI Test Suite (`manage.py test edqi --verbosity=1 --noinput`):** **94/94 passed in 91.437s** (`0` failures, `0` errors, `0` skipped).
- **Frontend Production Build (`npm.cmd run build`):** **Passed in 707ms**.

---

## 5. Remaining Limitations

- `RF_v2.0.0_20261004_080209` and `XGB_v2.0.0_20261004_080209` remain `AB_NYC_2019` domain-specific and accurately report `DOMAIN_MISMATCH` for non-Airbnb tabular files like `Persons.csv`.
- Exploratory universal ML (`Task A` & `Task B`) remains opt-in behind `Exploratory Shadow ML` and `NOT_PRODUCTION_APPROVED`.

# Project Progress Report — Enterprise AI Decision Intelligence Platform (EDIP / EDQI)

**Last Verified State:** 29 December 2026 (`2026-12-29`)  
**Repository:** `Enterprise-AI-Agentic-Platform`  
**Primary Focus of Latest Cycle:** Enterprise Data Quality Intelligence (EDQI) — Universal ML Routing, P0/P1/P2 Stabilization, Scorecard UI Simplification, SHAP Visualization, and Repository Hygiene.

---

## 1. Project Overview

- **Platform:** Enterprise AI Agentic Intelligence Platform (EDIP)
- **Module:** Enterprise Data Quality Intelligence (EDQI)
- **Objective:** Provide an offline-first, explainable enterprise data-quality assessment platform that combines **authoritative deterministic quality scoring** with **supplementary ML predictions**, **SHAP TreeExplainer attributions**, **anomaly detection**, and **end-to-end provenance & traceability**.
- **Offline-First Architecture:** All ingestion, deterministic scoring, ML inference (`scikit-learn`, `xgboost`), SHAP explanations, embeddings (`BAAI/bge-small-en-v1.5`, `all-MiniLM-L6-v2`), vector search (`FAISS` + NumPy fallback), and local LLM synthesis (`Ollama phi3.5:latest`) run strictly locally with zero external cloud APIs.
- **Current Verified Implementation Status:**
  - Deterministic EDQI scoring, grading, diagnostic findings, persistence, exports (`JSON`/`MD`/`CSV`), and Team/Personal repository isolation are **fully implemented and verified**.
  - Phase 1 domain-specific `AB_NYC_2019` classifiers (`Random Forest`, `XGBoost`) and generic tabular anomaly detection (`Isolation Forest`) are **active and verified**.
  - Universal Exploratory ML (`Task A` data quality + `Task B` extraction quality) and visual diverging `SHAP TreeExplainer` charts are **implemented and verified**, and remain explicitly labeled **Exploratory — Not Production Approved**.

---

## 2. System Architecture

| Component | Implementation | Status |
|---|---|---|
| **Backend API** | Django 5 + Django REST Framework + SimpleJWT (`127.0.0.1:8000`) | Implemented & Verified |
| **Frontend UI** | React 19 + Vite 8 + Bootstrap 5 (`localhost:5173`, `DataQualityExplainability.jsx`) | Implemented & Verified |
| **Primary Database** | PostgreSQL (`enterprise_db`, `localhost:5432`) with SQLite3 fallback | Implemented & Verified |
| **EDQI Assessment Pipeline** | `AssessDatasetQualityView` → file parsing → dimension analyzers → weighted score/grade → recommendations → persistence | Implemented & Verified |
| **Universal Feature Engineering** | `backend/edqi/feature_engineering/universal/` (`schema.py`, `extractors.py`, `pipeline.py`, `shadow_service.py`, `artifact_manager.py`, `shap_service.py`) | Implemented & Verified |
| **Phase 1 ML & Registry** | `TrainedModel` PostgreSQL registry + `trained_models/` (`RF_v2.0.0_20261004_080209`, `XGB_v2.0.0_20261004_080209`, `ISO_v1.0.0_20260922_102725`) | Implemented & Verified |
| **SHAP Explainability** | `SHAPTreeExplainer` (Phase 1) + `UniversalShapExplainer` (Exploratory) with reconstruction verification (`tol <= 1e-4`) | Implemented & Verified |
| **Persistence & History** | `PredictionHistory`, `ExplainabilityReport`, `EnterpriseDataQualityReport`, `QualityIssue`, `ExplainabilityRepository.list_reports()` | Implemented & Verified |
| **Exports** | `ExplanationExportView` (`JSON`, `MD`, `CSV`) + `ExplanationDetailView` | Implemented & Verified |
| **Authorization & Isolation** | `_user_can_access_document`, `_user_can_access_report`, Team vs Personal `RepositoryFolder` & `KnowledgeDocument` filtering | Implemented & Verified |
| **Async Task Queue (Optional)** | Celery Worker (`--pool=solo`) + Celery Beat (`--with-beat`) over Redis/Memurai | Optional / Implemented |

---

## 3. Deterministic EDQI Implementation

Deterministic EDQI (`backend/edqi/calculators/quality_score.py`, `quality_grade.py`) is **authoritative** and is never replaced or altered by exploratory ML predictions.

### Verified Tabular Dimension Weights (`QualityScoreCalculator.CATEGORY_WEIGHTS["tabular"]`)

| Dimension | Weight |
|---|---:|
| Completeness | `0.30` |
| Validity | `0.25` |
| Consistency | `0.20` |
| Uniqueness | `0.15` |
| Timeliness | `0.10` |

*Format-specific deterministic weights also exist for `pdf` (`extraction_integrity: 0.35`, `ocr_confidence: 0.25`, `page_coverage: 0.25`, `syntax_integrity: 0.15`), `text_doc` (`readability: 0.35`, `text_completeness: 0.35`, `encoding_validity: 0.15`, `structure_consistency: 0.15`), `image` (`resolution_quality: 0.35`, `ocr_extractability: 0.35`, `noise_ratio: 0.15`, `aspect_ratio_validity: 0.15`), and `json` (`schema_validity: 0.40`, `completeness: 0.30`, `syntax_integrity: 0.15`, `key_uniqueness: 0.10`).*

### Scoring Formula

$$\text{Final Score} = \frac{\sum (\text{Dimension Score} \times \text{Weight})}{\sum \text{Active Dimension Weights}}$$

### Grade Thresholds (`QualityGradeCalculator`)

| Grade | Score Range |
|---|---|
| `A+` | `95.0 – 100.0` |
| `A` | `90.0 – 94.99` |
| `B` | `80.0 – 89.99` |
| `C` | `70.0 – 79.99` |
| `D` | `60.0 – 69.99` |
| `F` | `0.0 – 59.99` (Below `60`) |

---

## 4. Supported File Formats

| Format | Deterministic EDQI | Phase 1 ML (`AB_NYC` / ISO) | Universal Exploratory ML | SHAP Applicability |
|---|---|---|---|---|
| **CSV** | Supported (Tabular) | RF/XGB (`AB_NYC_2019` only) + Isolation Forest (all tabular) | **Task A Random Forest** | Available (Task A RF / Phase 1 when `AB_NYC`) |
| **XLSX / XLS** | Supported (Tabular) | RF/XGB (`AB_NYC_2019` only) + Isolation Forest (all tabular) | **Task A Random Forest** | Available (Task A RF / Phase 1 when `AB_NYC`) |
| **JSON** | Supported (JSON) | Not Applicable | **Task A Random Forest** | Available (Task A RF) |
| **PDF** | Supported (PDF) | Not Applicable | **Task B Random Forest + Decision Tree** | Available (Task B RF & DT) |
| **TXT** | Supported (Text Doc) | Not Applicable | **Task B Random Forest + Decision Tree** | Available (Task B RF & DT) |
| **DOCX** | Supported (Text Doc) | Not Applicable | No current exploratory model | Not Applicable |
| **PNG / JPG / JPEG / TIFF / BMP** | Supported (Image/OCR) | Not Applicable | No current exploratory model | Not Applicable |

---

## 5. Existing Phase 1 ML Models

Phase 1 classifiers are strictly domain-restricted to `AB_NYC_2019`-compatible schemas and are **not** general-purpose enterprise classifiers.

### Random Forest (`RF_v2.0.0_20261004_080209`)
- **Artifact:** `trained_models/random_forest/RF_v2.0.0_20261004_080209/classifier.joblib`
- **Version / Dataset Version:** `2.0.0` / `v3.0.0_ABNYC` (`AB_NYC_2019.csv`)
- **Feature Schema:** 10 non-leaky `AB_NYC_2019` features (validated via `is_ab_nyc_compatible()` and `feature_pipeline.joblib`)
- **Classes:** `HIGH_QUALITY`, `MEDIUM_QUALITY`, `POOR_QUALITY`
- **Evaluation Metrics:** `Not verified` in this cycle (historical metrics recorded in `EDQI_FINAL_MODEL_EVALUATION.json`)
- **Supported Domain:** `AB_NYC_2019`-compatible tabular datasets only

### XGBoost (`XGB_v2.0.0_20261004_080209`)
- **Artifact:** `trained_models/xgboost/XGB_v2.0.0_20261004_080209/classifier.joblib`
- **Version / Dataset Version:** `2.0.0` / `v3.0.0_ABNYC` (`AB_NYC_2019.csv`)
- **Feature Schema:** Same verified 10-feature `AB_NYC_2019` schema
- **Classes:** `HIGH_QUALITY`, `MEDIUM_QUALITY`, `POOR_QUALITY`
- **Evaluation Metrics:** `Not verified` in this cycle (historical metrics recorded in `EDQI_FINAL_MODEL_EVALUATION.json`)
- **Supported Domain:** `AB_NYC_2019`-compatible tabular datasets only

### Isolation Forest (`ISO_v1.0.0_20260922_102725`)
- **Artifact:** `trained_models/isolation_forest/ISO_v1.0.0_20260922_102725/detector.joblib`
- **Version / Dataset Version:** `1.0.0` / `AB_NYC_2019_v2`
- **Feature Schema:** Generic 10 tabular quality metrics (`missing_fields`, `invalid_fields`, `duplicate_fields`, `record_age`, `quality_score`, `completeness_score`, `validity_score`, `consistency_score`, `uniqueness_score`, `timeliness_score`)
- **Purpose & Output:** Unsupervised anomaly detection across tabular datasets; returns `anomaly_status = AVAILABLE`, boolean `is_anomaly`, and numeric `anomaly_score` (never fabricates `False / 0.0` when not executed).

---

## 6. Universal Exploratory ML

Implemented in `backend/edqi/feature_engineering/universal/`:
- `schema.py` (`SCHEMA_VERSION = "1.0.0"`, unified `FEATURE_COLUMNS` across formats)
- `extractors.py` (`UniversalFeatureExtractor` for `CSV`, `XLSX`, `JSON`, `PDF`, `TXT`)
- `pipeline.py` (corpus/batch feature extraction)
- `shadow_service.py` (`ShadowAssessmentService` running isolated exploratory inference)
- `artifact_manager.py` (`ExploratoryArtifactManager` loading `backend/edqi/ml_engine/exploratory_artifacts/`)
- `shap_service.py` (`UniversalShapExplainer`)

**Format Routing:**
- **Task A (Data-Quality Classification):** `CSV`, `XLSX`, `JSON` → `task_a_rf_v1.0.0.joblib` (`Task A Random Forest`)
- **Task B (Extraction-Quality Classification):** `PDF`, `TXT` → `task_b_rf_v1.0.0.joblib` (`Task B Random Forest`) + `task_b_dt_v1.0.0.joblib` (`Task B Decision Tree`)
- **Unsupported Exploratory Formats:** `DOCX`, `PNG/JPG` (deterministic EDQI only)

**Designation:** All Universal models remain **EXPLORATORY — NOT_PRODUCTION_APPROVED**.

---

## 7. Dataset and Training Inventory

Verified directly against `backend/EDQI New Dataset/Prepared/Labels/ground_truth_labels.csv` and `backend/edqi/ml_engine/exploratory_artifacts/*.meta.json` (full SHA-256 registry in [DATASET_INVENTORY.md](file:///c:/Final%20Year%20Project/Enterprise-AI-Agentic-Platform-main/backend/EDQI%20New%20Dataset/DATASET_INVENTORY.md)):

- **Total Corpus Samples:** `3,513` (`1,153` `CLEAN_BASELINE`, `2,360` controlled corrupted variants)
- **Sources & Formats:** `11` `original_dataset_id` sources across `5` formats (`PDF: 3,369`, `CSV: 90`, `XLSX: 18`, `JSON: 18`, `TXT: 18`)
- **Task A (Data Quality):** `126` labeled samples (`HIGH_QUALITY: 24`, `MEDIUM_QUALITY: 42`, `POOR_QUALITY: 60`) across `8` sources; split `42 train / 42 val / 42 test`.
  - `task_a_rf_v1.0.0` metadata metrics: `val` balanced_accuracy `1.0` / macro_f1 `1.0`, `test` balanced_accuracy `1.0` / macro_f1 `1.0`. **Limitation:** Small 126-sample corpus; `1.0` test score does **not** prove broad enterprise generalization.
- **Task B (Extraction Quality):** `3,387` labeled samples (`HIGH_QUALITY: 1,129`, `MEDIUM_QUALITY: 1,129`, `POOR_QUALITY: 1,129`) across `3` sources; split `2,364 train / 510 val / 513 test`.
  - `task_b_rf_v1.0.0` metadata metrics: `val` balanced_accuracy `0.7706` / macro_f1 `0.7678`, `test` balanced_accuracy `0.7739` / macro_f1 `0.7726`.
  - `task_b_dt_v1.0.0` metadata metrics: `val` balanced_accuracy `0.7275` / macro_f1 `0.6746`, `test` balanced_accuracy `0.7271` / macro_f1 `0.6822`.
  - **Limitation:** Labels derive from synthetic truncation/line-drop transformations (`T_PDF_MED_PARTIAL_OCR`, `T_PDF_POOR_UNREADABLE`, `T_TXT_MED_PARTIAL_TRUNC`, `T_TXT_POOR_GARBLED`), not real-world OCR ground truth or CER evaluation.

---

## 8. SHAP Explainability

- **Backend (`shap_service.py` & `shap_engine.py`):** Uses `shap.TreeExplainer` with multiclass class-index selection for the predicted class, exact feature-to-SHAP mapping, signed positive/negative contributions, `base_value`, `expected_prediction_probability`, `reconstructed_output`, `reconstruction_error`, and `reconstruction_verified` (`reconstruction_error <= 1e-4`).
- **Failure Handling:** Independent per-model `try/except` ensures SHAP failures log tracebacks without erasing model predictions; unavailable SHAP never displays fabricated values.
- **Frontend (`ShapDivergingChart` in `DataQualityExplainability.jsx`):** Renders a horizontal diverging bar chart per model with a `0` reference line, green bars (`Features Supporting Prediction`), red bars (`Features Opposing Prediction`), sorting by `|SHAP|` descending (top 10 + `Show More`/`Show Less`), exact signed SHAP values, and the disclaimer that SHAP values represent model contributions, not causal proof.

---

## 9. Recent Critical Fixes — P0

- **P0.1 — Original File Byte Preservation:** Removed premature `file_bytes` deletion in `AssessDatasetQualityView.post()` so CSV/XLSX bytes remain available for `ShadowAssessmentService`, enabling live Task A + SHAP execution for both local uploads and repository documents.
- **P0.2 — Main AI Status Correction:** Updated main AI Analysis Status derivation so Phase 1 `AB_NYC_2019` domain mismatch no longer hides successful Universal ML and SHAP results.
- **Regression Coverage:** Verified by 9 dedicated tests in `backend/edqi/tests/test_p0_universal_ml_and_status.py`.

---

## 10. P1/P2 Implementations & UI Simplification

- **P1.1:** `_run_shadow_safely()` logs full tracebacks internally with `execution_stage` while returning safe API payloads; SHAP exceptions no longer erase predictions.
- **P1.2 & P1.4:** `ExplainabilityRepository.list_reports()` and `ExplanationHistoryView` expose persisted `overall_ml_status`, `anomaly_status`, `is_anomaly`, `anomaly_score`, and `exploratory_shadow` summary without N+1 queries or re-running inference; removed `.json` from `is_non_tabular_ext` and added `Q(metadata__source_type="team")` so multi-record Team assessments appear in Team history.
- **P1.3:** Task B evaluates `task_b_rf` and `task_b_dt` independently (`COMPLETED` / `PARTIALLY_COMPLETED` / `FAILED`), preserving successful model predictions and SHAP on partial failure.
- **P2.1:** `overall_ml_status` counts only applicable failures (`APPLIED`, `PARTIALLY_APPLIED`, `ANOMALY_DETECTION_ONLY`, `FAILED`, `NOT_SUPPORTED`).
- **P2.2 & P2.3:** Expanded local file picker (`CSV`, `XLSX`, `XLS`, `JSON`, `PDF`, `DOCX`, `TXT`, `PNG`, `JPG`, `JPEG`, `TIFF`, `BMP`) and removed manual `Exploratory Shadow ML` / `On-demand Shadow SHAP` checkboxes.
- **P2.4 & Scorecard Redesign:** Removed `NOT_APPLICABLE`, `DOMAIN_MISMATCH`, and `Task A`/`Task B` jargon from `DataQualityExplainability.jsx`; displays only executed models, dedicated **Anomaly Detection** card when Isolation Forest executes, upgraded typography (`12–19px`), and per-model `ShapDivergingChart` visualizations.
- **Authorization Hardening:** Enforced `_user_can_access_report` / `_user_can_access_document` on `RecommendationHistoryView` and `RecommendationPredictionDetailView` (including `prediction__prediction_id`, `execution_trace["document_id"]`, and `404` for unknown/unauthorized predictions).

---

## 11. Live Assessment Results (Verified `2026-12-29`)

Executed against the live Django server (`http://127.0.0.1:8000/api/v1/edqi/assess/`) after all backend and frontend edits:

| Dataset | Format | EDQI Score (Grade) | Overall ML Status | Executed Models & Predictions | SHAP Status |
|---|---|---:|---|---|---|
| `Dirty_Sales_Enterprise_500.csv` | CSV | `96.7` (`A+`) | `APPLIED` | Random Forest (`Task A`) | `AVAILABLE` |
| `01_Employee_Master_250.xlsx` | XLSX | `98.8` (`A+`) | `APPLIED` | Random Forest: `HIGH_QUALITY` (`70.4%`) + Isolation Forest (`is_anomaly=True`, `0.1028`) | `AVAILABLE` (`pos=5`, `neg=5`, `verified=True`) |
| `movies_test.json` | JSON | `97.9` (`A+`) | `APPLIED` | Random Forest (`Task A`) | `AVAILABLE` |
| `06_HR_Policy_Handbook.pdf` | PDF | `97.0` (`A+`) | `APPLIED` | Random Forest + Decision Tree (`Task B`) | `AVAILABLE` |
| `07_EHS_Safety_Report.pdf` | PDF | `97.0` (`A+`) | `APPLIED` | Random Forest: `HIGH_QUALITY` (`51.0%`), Decision Tree: `MEDIUM_QUALITY` (`50.2%`) | `AVAILABLE` (RF `pos=5/neg=1`, DT `pos=2/neg=1`, both `verified=True`) |
| `README.txt` | TXT | `81.8` (`B`) | `APPLIED` | Random Forest: `MEDIUM_QUALITY` (`64.1%`), Decision Tree: `MEDIUM_QUALITY` (`83.2%`) | `AVAILABLE` (RF `pos=5/neg=3`, DT `pos=3/neg=0`, both `verified=True`) |
| `10_OCR_Operations_Notice.png` | PNG | `93.9` (`A`) | `NOT_SUPPORTED` | Deterministic EDQI only | `NOT_APPLICABLE` |

*History (`GET /api/v1/edqi/explanations/`) and detail reopening (`GET /api/v1/edqi/explanations/<report_id>/`) matched live assessment statuses without re-running inference.*

---

## 12. Current Test and Build Status

- **Complete EDQI Suite (`cd backend; ..\.venv\Scripts\python.exe manage.py test edqi --verbosity=1 --noinput`):** **109/109 passed**, `0` failed, `0` skipped (`96.060s`).
- **Django System Check (`manage.py check`):** **0 issues** (`0 silenced`).
- **Frontend Production Build (`cd frontend; npm.cmd run build`):** **Passed** (`vite build` in `684ms`).
- **Frontend Linter (`cd frontend; npm.cmd run lint`):** **0 errors** (`42` pre-existing warnings in other files).
- **Historical Knowledge Assistant / Auth / Common Baselines (28 Dec 2026):** `knowledge_assistant` `116/116` (`--exclude-tag=live_llm`), `common` `9/9`, `authentication` `6/6`.

---

## 13. Known Limitations

- Universal exploratory models (`task_a_rf_v1.0.0`, `task_b_rf_v1.0.0`, `task_b_dt_v1.0.0`) are **not production-approved**.
- Task A has a small labeled training corpus (`126` samples total, `42` train).
- Task B uses synthetic truncation/line-drop extraction labels rather than real-world OCR ground truth or CER evaluation.
- `DOCX` and `PNG/JPG` have no exploratory ML models; deterministic EDQI applies.
- Phase 1 `Random Forest` and `XGBoost` remain restricted to `AB_NYC_2019`-compatible schemas.
- `Isolation Forest` performs unsupervised anomaly detection, not supervised quality classification.
- `SHAP` values are associative model explanations, not causal proof.

---

## 14. Current Project Status and Next Steps

- **Fully Implemented:** Deterministic EDQI across 7+ formats, Phase 1 `AB_NYC` RF/XGB + generic tabular Isolation Forest, Universal Exploratory Task A/B + TreeSHAP, simplified AI Analysis & diverging SHAP UI, PostgreSQL persistence, exports, and Team/Personal authorization isolation.
- **Implemented — Requires Additional Validation:** Larger, multi-domain labeled Task A training corpus and real OCR CER-grounded Task B training/validation before any production promotion.
- **Next Steps:** Review `git status` / `git diff` and commit verified EDQI improvements cleanly; expand Task A/B training data in future ML iterations.

---

## 15. Historical Platform Roadmap & Knowledge Assistant Log (19–28 December 2026)

*Preserved from prior `PROJECT_PROGRESS.md` entries for continuity:*
- **Phases 0–3:** Modular Django + React/Vite architecture, SHA-256/MIME ingestion, canonical repository schema, Team/Personal isolation, BI Dashboard.
- **Phase 5 (EKCD) & Hybrid KG (24 Dec):** `ekcd/graph_service.py` implementing shared Team Graph + per-user isolated Personal Graph in `NetworkX MultiDiGraph`.
- **Phase 6 (Knowledge Assistant, 20–28 Dec):** NLU cue normalization, deterministic `structured_analytics.py`, Indian Rupee (`₹`) / lakh / crore formatting, numerical/currency/FY validation, 4-section summary normalization, `authentication` `401` deleted-user refresh fix, `client.js` concurrent refresh mutex, Grounded Response Console Markdown rendering, and `run_project.py` single-command launcher.
- **Phases 7–8:** `policy_simulator` (RandomForest + TreeSHAP workforce impact simulation) and Celery/Redis/IMAP async ingestion (`ingestion/tasks.py`).

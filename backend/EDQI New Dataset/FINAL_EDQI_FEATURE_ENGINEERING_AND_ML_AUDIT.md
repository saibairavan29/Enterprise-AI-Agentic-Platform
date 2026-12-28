# FINAL EDQI FEATURE ENGINEERING AND ML AUDIT (PROMPT 2)

**Date:** 2026-12-28  
**Schema Version:** `1.0.0` (`backend/edqi/feature_engineering/universal/schema.py`)  
**Scope:** Format-aware feature engineering (`CSV`, `XLSX`, `JSON`, `TXT`, `PDF`), feature validation, leakage verification, and evidence-based ML feasibility assessment. *(SHAP and EDQI integration are excluded and deferred to Prompt 3.)*

---

## 1. Implemented Architecture

`Input File / Payload → Format Detection → Format-Specific Extractor (CSV / XLSX / JSON / TXT / PDF) → Feature Normalization → CommonFeatureRecord (v1.0.0) → Schema & Leakage Validation → ML Feature Dataset`

- **Package Location:** `backend/edqi/feature_engineering/universal/`
  - `__init__.py`
  - `schema.py` (`SCHEMA_VERSION = "1.0.0"`, `PROVENANCE_COLUMNS`, `FEATURE_SCHEMA`, `FEATURE_COLUMNS`, `CommonFeatureRecord`)
  - `extractors.py` (`CSVFeatureExtractor`, `XLSXFeatureExtractor`, `JSONFeatureExtractor`, `TXTFeatureExtractor`, `PDFFeatureExtractor`, `UniversalFeatureExtractor`)
  - `pipeline.py` (dataset generation, leakage validation, and exploratory ML assessment)
- **Existing EDQI Preservation:** `AB_NYC_2019` models, `feature_generator.py`, `QualityScoreCalculator`, weights, thresholds, and SHAP remain 100% untouched.

---

## 2. Feature Schema & Exact Definitions

- **Provenance Columns (7, excluded from `X`):** `sample_id`, `source_dataset`, `original_file`, `source_group`, `format`, `partition`, `schema_version`.
- **Modality & Applicability Indicators (13 flags):** `is_tabular`, `is_semi_structured`, `is_unstructured_text`, `is_document_pdf`, `extraction_failed`, `app_missing_ratio`, `app_duplicate_ratio`, `app_invalid_value_ratio`, `app_type_consistency`, `app_schema_conformity`, `app_outlier_ratio`, `app_temporal_validity`, `app_text_metrics`.
- **Quantitative Features (18 numeric features):** `record_or_unit_count`, `field_or_column_count`, `completeness_ratio`, `missing_value_ratio`, `duplicate_ratio`, `invalid_value_ratio`, `type_consistency_ratio`, `schema_conformity_ratio`, `constant_field_ratio`, `unique_key_ratio`, `outlier_ratio`, `temporal_validity_ratio`, `empty_unit_ratio`, `encoding_anomaly_ratio`, `text_char_count`, `text_coverage_per_unit`, `truncation_indicator`, `structural_consistency_score`.
- **Missing vs N/A Handling:** Non-applicable features are stored as `NaN` alongside explicit `app_* = 0` flags (never `-1.0` sentinels).

---

## 3. Format-Wise Extraction Results (`universal_features_v1.csv`)

- **Total Extracted Rows:** `3,513` (`3,513` unique `sample_id`s, `0` extraction failures)
  - `PDF`: `3,369` (`1,123` unique `text_sha1` × 3 extraction states)
  - `CSV`: `90` (`5` source datasets × `3` partitions × `6` states)
  - `XLSX`: `18` (`1` workbook × `3` partitions × `6` states; sheet provenance preserved without merging sheets)
  - `JSON`: `18` (`2` sources × `3` partitions × `3` states)
  - `TXT`: `18` (`2` log sources × `3` partitions × `3` states)
- **DOCX / PNG / JPG:** Not implemented in this phase (`0` corpus samples).

---

## 4. Label Availability & Leakage Validation

- **Task A (`data_quality_label`):** `126` labeled batches (`HIGH_QUALITY: 24`, `MEDIUM_QUALITY: 42`, `POOR_QUALITY: 60`; `train=42 / val=42 / test=42`); `3,387` `UNLABELED` (`PDF` + `TXT`).
- **Task B (`extraction_quality_label`):** `3,387` labeled samples (`HIGH_QUALITY: 1,129`, `MEDIUM_QUALITY: 1,129`, `POOR_QUALITY: 1,129`; `train=2,364 / val=510 / test=513`); `126` `UNLABELED` (`CSV` + `XLSX` + `JSON`).
- **Leakage Checks (`leakage_and_feature_validation.json`):**
  - `pdf_source_group_overlaps`: `[0, 0, 0]` (`train ∩ val = ∅`, `train ∩ test = ∅`, `val ∩ test = ∅`).
  - `SimpleImputer(strategy="median")` fitted strictly on `train` before transforming `val` and `test`.

---

## 5. ML Feasibility & Exploratory Experiments

### Task A — Data Quality (`FEATURE_ENGINEERING_AND_EXPLORATORY_BASELINE_ONLY`)
- **Feasibility:** Only `42` training batch samples across `8` source datasets — **insufficient for generalizable ML training**.
- **Exploratory Metrics (`test`, `N=42`):**
  - `DummyMostFrequent`: Balanced Accuracy = `0.3333`, Macro F1 = `0.2151`
  - `RandomForest_100`: Macro F1 = `1.0000` *(inflated because `train` and `test` share the exact same 8 dataset schemas and synthetic defect patterns — NOT evidence of unseen-dataset generalization)*.

### Task B — Extraction Quality (`CONTROLLED_EXPLORATORY_TRAINING_SINGLE_DOMAIN`)
- **Feasibility:** `2,364` train / `510` val / `513` test samples, but dominated by single-domain receipt PDFs (`3,369 / 3,387`).
- **Exploratory Metrics:**
  - `DummyMostFrequent`: Val `bal_acc=0.3333, macro_f1=0.1667` | Test `bal_acc=0.3333, macro_f1=0.1667`
  - `DecisionTree_d3`: Val `bal_acc=0.7275, macro_f1=0.6746` | Test `bal_acc=0.7271, macro_f1=0.6822`
  - `RandomForest_100`: Val `bal_acc=0.7706, macro_f1=0.7678` | Test `bal_acc=0.7739, macro_f1=0.7726` (Test CM: `[[126, 45, 0], [71, 100, 0], [0, 0, 171]]`).

---

## 6. Known Limitations & Remaining Dataset Requirements

1. `DOCX`, `PNG`, and `JPG` are unrepresented (`0` samples).
2. Task A has only `126` labeled batch samples (`42` train), requiring `20+` additional independent tabular/XLSX/JSON datasets before production ML training.
3. Task B is single-domain (receipt PDFs + system log TXTs) and requires multi-domain PDF/TXT/OCR documents before general-purpose claims.

---

## 7. Files Created & Test Results

- **Created Code:** `backend/edqi/feature_engineering/universal/{__init__.py, schema.py, extractors.py, pipeline.py}`
- **Created Tests:** `backend/edqi/tests/test_universal_feature_engineering.py`
- **Test Results:**
  - `manage.py test edqi.tests.test_universal_feature_engineering --verbosity=2`: **7/7 passed in 0.101s** (`0` skipped).
  - `manage.py test edqi --verbosity=1`: **86/86 passed in 68.819s** (`0` failures, `0` errors, `0` skipped).
- **Generated Data/Reports:** `backend/EDQI New Dataset/Prepared/Features/{universal_features_v1.csv, feature_schema_v1.json, leakage_and_feature_validation.json, ml_feasibility_and_exploratory_results.json}` and `backend/EDQI New Dataset/FINAL_EDQI_FEATURE_ENGINEERING_AND_ML_AUDIT.md`.
- **Final Readiness Status:** **READY** for format-aware feature extraction (`CSV`, `XLSX`, `JSON`, `TXT`, `PDF`); **NOT READY** for production general-purpose ML training or Prompt 3 EDQI integration until missing modalities and multi-source Task A datasets are added.

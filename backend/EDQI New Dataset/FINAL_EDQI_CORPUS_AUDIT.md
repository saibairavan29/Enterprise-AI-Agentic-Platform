# FINAL EDQI TRAINING CORPUS AUDIT AND READINESS VERIFICATION

**Audit Date:** 2026-12-28  
**Target Architecture:** Option A — One shared general-purpose ML model using format-aware feature extraction and a common quality-feature representation (`CSV`, `XLSX`, `JSON`, `PDF`, `DOCX`, `TXT`, `PNG`, `JPG`).  
**Benchmark Isolation:** `AB_NYC_2019` remains a separate domain-specific benchmark and is completely excluded from this corpus.

---

## 1. Executive Summary

All three corpus audit inconsistencies (the `126` unsupported extraction-quality labels, the `90` duplicate-content PDFs producing `270` redundant samples, and strict separation of data-quality vs extraction-quality targets) have been resolved and revalidated under `backend/EDQI New Dataset/Prepared/`.

- **Total Prepared Samples:** `3,513` (`1,153` clean baselines, `2,360` controlled corrupted variants) across **11 independent source datasets** and **5 modalities** (`PDF`, `CSV`, `XLSX`, `JSON`, `TXT`), plus `10` `UNLABELED` raw sources (`26,091` units) and `90` manifest-tracked redundant duplicate PDFs (`pdf_duplicates_manifest.json`).
- **Exact Target Reconciliation:**
  - `data_quality_label`: `126` labeled (`90` CSV + `18` XLSX + `18` JSON) and `3,387` `UNLABELED` (`3,369` PDF + `18` TXT).
  - `extraction_quality_label`: `3,387` labeled (`3,369` PDF + `18` TXT) and `126` `UNLABELED` (`90` CSV + `18` XLSX + `18` JSON).
- **Readiness Verdict:** **PDF Extraction-Quality** (`3,369` unique-content docs) is **READY WITH LIMITATIONS** (single receipt domain); **CSV/XLSX/JSON/TXT** are **READY WITH LIMITATIONS** for parser/feature prototyping or **NOT READY** for standalone ML training due to batch-level sample counts (`90`/`18`/`18`/`18`); **DOCX/PNG/JPG** and **Full Multi-Format General-Purpose ML Training** remain **NOT READY**.

---

## 2. Corrected Existing Corpus Findings

1. **126 Structured Extraction Labels Corrected:** The `126` structured batches (`90` CSV, `18` XLSX, `18` JSON) previously carried `extraction_quality_label = HIGH_QUALITY` without extraction-defect evidence. All `126` are now `extraction_quality_label = UNLABELED`.
2. **PDF Duplicate Redundancy Eliminated (`3,639` → `3,369`):** Out of `1,213` text-layer PDFs, `90` were exact `text_sha1` duplicates of `1,123` canonical documents. Retaining `1` canonical document per unique `text_sha1` yields **`1,123 × 3 = 3,369`** non-redundant PDF samples (`1,123` clean + `2,246` degraded). Original PDFs remain untouched, and the `90` duplicates are logged in `Prepared/Manifests/pdf_duplicates_manifest.json`.
3. **CSV/XLSX/JSON Batch Granularity:** `ground_truth_labels.csv` tags structured samples as `dataset_partition_batch` (preserving `original_dataset_id`, `original_record_count`, and `source_group_count`).

---

## 3. Dataset Expansion and Sources

Seven public datasets were downloaded to `backend/EDQI New Dataset/Expanded_Sources/` (`download_manifest.json`):

| File | Source & Download URL | License | Domain | Format | Records | Clean Baseline |
|---|---|---|---|---|---:|---:|
| `hr_ibm_attrition.csv` | IBM AIF360 (`raw.githubusercontent.com/IBM/employee-attrition-aif360/master/data/emp_attrition.csv`) | Apache-2.0 | HR | CSV | 1,470 | 1,470 |
| `healthcare_heart_cleveland.csv` | UCI ML Repository (`archive.ics.uci.edu/ml/machine-learning-databases/heart-disease/processed.cleveland.data`) | CC BY 4.0 | Healthcare | CSV | 303 | 297 (`6` `'?'` `UNLABELED`) |
| `xlsx_sample_financial.xlsx` | Microsoft Financial Sample (`go.microsoft.com/fwlink/?LinkID=521962`) | Public Sample | Retail / Finance | XLSX | 700 | 700 |
| `json_movies_vega.json` | Vega Datasets (`raw.githubusercontent.com/vega/vega-datasets/main/data/movies.json`) | BSD-3-Clause | Media / Catalog | JSON | 3,201 | 3,200 (`1` null `Title` `UNLABELED`) |
| `json_nobel_prizes.json` | Nobel Prize Open Data (`api.nobelprize.org/v1/prize.json`) | CC0 | Reference Records | JSON | 688 | 639 (`49` empty laureates `UNLABELED`) |
| `it_logs_bgl_sample.txt` | LogHub BGL 2k (`raw.githubusercontent.com/logpai/loghub/master/BGL/BGL_2k.log`) | MIT | IT/System Logs | TXT | 2,000 lines | 2,000 lines |
| `it_logs_hdfs_sample.txt` | LogHub HDFS 2k (`raw.githubusercontent.com/logpai/loghub/master/HDFS/HDFS_2k.log`) | MIT | IT/System Logs | TXT | 2,000 lines | 2,000 lines |

*Unexpanded Modalities:* `DOCX`, `PNG`, and `JPG` have `0` downloaded external datasets.

---

## 4. Clean Baseline Verification

- **Verified Clean Baselines (100% clean):** `trx-extra-10k.csv` (`10,000` rows), `hr_ibm_attrition.csv` (`1,470` rows), `xlsx_sample_financial.xlsx` (`700` rows), `it_logs_bgl_sample.txt` (`2,000` lines), `it_logs_hdfs_sample.txt` (`2,000` lines).
- **Partially Clean Baselines:** `retail_store_sales.csv` (`7,579` / `12,575`), `dirty_cafe_sales.csv` (`3,089` / `10,000`), `healthcare_heart_cleveland.csv` (`297` / `303`), `json_movies_vega.json` (`3,200` / `3,201`), `json_nobel_prizes.json` (`639` / `688`), `Scanned_Receipts` (`1,123` unique-content text-layer PDFs out of `1,252`).
- **Dirty / Unsuitable Only (`UNLABELED`):** `us-shein-appliances-3987.csv` (`3,986`), `trx-10k.csv` (`10,000`), `trx-99.csv` (`99`), `trx.csv` (`4`), and `39` image-only PDFs.

---

## 5. Ground-Truth Label Audit

Recalculated from `Prepared/Labels/ground_truth_labels.csv` (`3,513` rows, `0` duplicate `sample_id`s, `0` circular EDQI-score labels):

| Target Class | `data_quality_label` | `extraction_quality_label` |
|---|---:|---:|
| `HIGH_QUALITY` | 24 (`15` CSV, `3` XLSX, `6` JSON) | 1,129 (`1,123` PDF, `6` TXT) |
| `MEDIUM_QUALITY` | 42 (`30` CSV, `6` XLSX, `6` JSON) | 1,129 (`1,123` PDF, `6` TXT) |
| `POOR_QUALITY` | 60 (`45` CSV, `9` XLSX, `6` JSON) | 1,129 (`1,123` PDF, `6` TXT) |
| `UNLABELED` | 3,387 (`3,369` PDF, `18` TXT) | 126 (`90` CSV, `18` XLSX, `18` JSON) |
| **Total** | **3,513** | **3,513** |

---

## 6. Data Quality vs Extraction Quality

- **Data Quality Target (`126` labeled batch samples):** `CSV` (`90`), `XLSX` (`18`), and `JSON` (`18`) measure schema, completeness, type, duplicate, and arithmetic/domain defects; `extraction_quality_label = UNLABELED`.
- **Extraction Quality Target (`3,387` labeled samples):** `PDF` (`3,369` unique-content document samples) and `TXT` (`18` log batches) measure text-extraction coverage and encoding/truncation integrity; `data_quality_label = UNLABELED`.

---

## 7. Sample Independence and Diversity

- **Independent Source Datasets:** `11` (`5` CSV, `1` XLSX, `2` JSON, `2` TXT, `1` PDF).
- **PDF Uniqueness:** `1,123` unique `text_sha1` documents × `3` extraction states = `3,369` non-redundant PDF samples (`0` duplicate-text PDFs in the training corpus).
- **Structured Batch Granularity:** `CSV` (`90`), `XLSX` (`18`), `JSON` (`18`), and `TXT` (`18`) are `144` **partition-level batch files** representing `27,274` clean source records/lines and their controlled corrupted variants.

---

## 8. Leakage and Partition Audit

- **Partition Split (`SEED = 20261228`):** `train: 2,406` (`68.49%`), `val: 552` (`15.71%`), `test: 555` (`15.80%`).
- **Leakage Verification (`validate_final_corpus.py`):**
  - PDF `text_sha1` cross-partition overlaps: `[0, 0, 0]` (`train ∩ val = ∅`, `train ∩ test = ∅`, `val ∩ test = ∅`).
  - CSV & XLSX source-group cross-partition overlaps: `0` across all 6 tabular sources.
- **Generalization Scope:** The `test` set evaluates **unseen records/documents from the 11 known source datasets**, not unseen modalities (`DOCX`, `PNG`, `JPG`) or unseen datasets.

---

## 9. Modality and Domain Coverage

- **Modalities:** `PDF` (`3,369`), `CSV` (`90` batches / `5` sources), `XLSX` (`18` batches / `1` source), `JSON` (`18` batches / `2` sources), `TXT` (`18` batches / `2` sources). Missing: `DOCX` (`0`), `PNG` (`0`), `JPG` (`0`).
- **Domains Represented (10):** `Receipts/Invoices` (`3,369`), `Banking` (`18`), `Retail` (`18`), `Cafe/POS` (`18`), `HR` (`18`), `Healthcare` (`18`), `Retail/Finance` (`18`), `IT/System Logs` (`18`), `Media/Catalog` (`9`), `Reference Records` (`9`). Missing: `Logistics/Supply Chain`, `Enterprise Policy/Legal Documents`.

---

## 10. Final Corpus Statistics

- **Total Prepared Samples:** `3,513` (`1,153` clean baselines + `2,360` corrupted variants)
- **Redundant Duplicate PDFs Excluded (Manifested):** `90` (`270` redundant samples removed)
- **Unlabeled Raw Sources:** `10` sources (`26,091` units in `unlabeled_raw_sources.csv`)
- **Missing / Empty Output Files:** `0`
- **Original Files Modified:** `0`

---

## 11. Remaining Limitations

1. **Missing Modalities (`0` samples):** `DOCX`, `PNG`, and `JPG` have no training samples.
2. **Batch-Level Sample Size for Structured Formats:** `90` CSV, `18` XLSX, `18` JSON, and `18` TXT batch files are sufficient for parser/feature prototyping, not for training a high-variance dataset-level classifier without additional independent sources.
3. **Single-Domain PDF & XLSX:** `PDF` is 100% receipts (`Scanned_Receipts`), and `XLSX` is 100% `xlsx_sample_financial.xlsx`.
4. **Missing Domains:** `Logistics/Supply Chain` and `Enterprise Policy/Legal` remain absent.

---

## 12. Training Readiness Matrix

| Corpus Component | Readiness Decision | Evidence |
|---|---|---|
| 1. CSV corpus | **READY WITH LIMITATIONS** | `5` independent domains (`90` batches, `22,435` clean rows), clean baselines & leak-free splits; limited dataset-level batch count. |
| 2. PDF data-quality corpus | **NOT READY** | `3,369` PDFs have `data_quality_label = UNLABELED` (no independent business-data ground truth). |
| 3. PDF extraction-quality corpus | **READY WITH LIMITATIONS** | `3,369` `text_sha1`-deduplicated samples (`1,123 × 3`), `0` leakage; single receipt domain only. |
| 4. XLSX corpus | **READY WITH LIMITATIONS** | `1` verified source (`700` clean rows, `18` batches); needs additional multi-sheet XLSX sources before ML training. |
| 5. JSON corpus | **READY WITH LIMITATIONS** | `2` verified sources (`3,839` clean objects, `18` batches); needs deeper nested enterprise JSON sources. |
| 6. DOCX corpus | **NOT READY** | `0` samples. |
| 7. TXT corpus | **READY WITH LIMITATIONS** | `2` verified log sources (`4,000` lines, `18` extraction-labeled batches); no prose/policy TXT documents. |
| 8. PNG corpus | **NOT READY** | `0` standalone PNG samples. |
| 9. JPG corpus | **NOT READY** | `0` standalone JPG samples. |
| 10. Full multi-format corpus | **NOT READY** | Missing `DOCX`, `PNG`, `JPG`, `PDF` data-quality labels, and multi-source `XLSX`/`JSON`/`TXT` diversity. |

---

## 13. Final Recommendation

1. **Ready for Prompt 2 Feature-Extraction Prototyping (`CSV`, `XLSX`, `JSON`, `TXT`, `PDF` Extraction-Quality):** The reconciled, leak-free `3,513`-sample corpus supports building and validating the **Option A format-aware feature-extraction pipeline**.
2. **Do NOT train the production general-purpose multi-format ML model yet:** Before full model training, ingest public `DOCX`, `PNG`, and `JPG` datasets (plus additional `XLSX`/`JSON` sources) and keep `AB_NYC_2019` isolated as its domain benchmark.

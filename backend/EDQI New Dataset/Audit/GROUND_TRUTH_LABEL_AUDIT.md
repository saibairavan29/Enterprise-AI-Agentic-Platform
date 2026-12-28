# Ground-Truth Label Audit — `backend/EDQI New Dataset/`

**Audit Date:** 2026-12-28

---

## 1. Ground-Truth Label Inventory

Every downloaded and extracted dataset was inspected for existing quality classification labels (`HIGH_QUALITY`, `MEDIUM_QUALITY`, `POOR_QUALITY`), error flags, defect-category annotations, expected clean values, or validation outcomes.

| Dataset | Existing Quality Labels? | Defect Annotations / Expected Values? | Supports `HIGH` / `MEDIUM` / `POOR` Out of the Box? |
|---|---|---|---|
| `dirty_cafe_sales.csv` | **None** | **None** (contains `ERROR`/`UNKNOWN` strings and blanks, but no row- or dataset-level quality label) | **No** — requires controlled labeling / clean-vs-corrupted pairing |
| `retail_store_sales.csv` | **None** | **None** (contains missing values, no quality label) | **No** — requires controlled labeling / clean-vs-corrupted pairing |
| `us-shein-appliances-3987.csv` | **None** | **None** (raw scraped table, no quality label) | **No** — requires controlled labeling |
| `Dirty Iranian Transactions` (`trx*.csv`) | **None** | **None** (`trx-extra-10k.csv` is clean and `trx-10k.csv`/`trx-99.csv` are dirty, but no label column exists) | **No** — requires controlled labeling |
| `Scanned Receipts` (`1,252` PDFs) | **None** | **None** (`index.txt` only lists file paths; `README.md` has no quality labels) | **No** — requires OCR/extraction validation & controlled labeling |

---

## 2. Critical Anti-Leakage Finding

1. **Missing values != ground-truth labels:** The presence of `ERROR`, `UNKNOWN`, `NaN`, or negative values proves that defects exist, **not** that a supervised classification target exists.
2. **No circular score-to-label generation:** Generating labels by running `QualityScoreCalculator` on these files and training RF/XGBoost to predict the resulting grade would create **circular target leakage** (the model would merely approximate deterministic rules).
3. **Required Labeling Protocol (Future Approved Phase):**
   - Start from verified clean baselines (e.g., `trx-extra-10k.csv`, cleaned subsets of `retail_store_sales.csv` / `dirty_cafe_sales.csv`, and verified text-layer PDFs from `Scanned_Receipts`).
   - Apply **controlled, parameterized defect injection** (missing mandatory fields, invalid types, malformed dates, duplicate keys, conflicting arithmetic totals, OCR degradation/blur/rotation, truncated PDFs/DOCX/JSON) with known severity tiers (`HIGH_QUALITY`, `MEDIUM_QUALITY`, `POOR_QUALITY`) **or** independent human-reviewed quality annotations.
   - Split **by original source dataset/document ID** *before* creating corrupted variants so clean and corrupted versions of the same record/document never appear in both train and test sets.

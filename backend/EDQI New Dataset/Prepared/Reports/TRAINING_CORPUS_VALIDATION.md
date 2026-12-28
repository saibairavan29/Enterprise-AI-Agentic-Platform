# Training Corpus Validation — `backend/EDQI New Dataset/Prepared/`

**Validation Date:** 2026-12-28  
**Machine-Readable Output:** `Prepared/Manifests/validation_summary.json`

---

## 1. Automated Validation Checks

| Check | Result |
|---|---|
| Total labeled samples | **3,693** |
| Clean (`HIGH_QUALITY`) samples | **1,222** |
| Corrupted samples | **2,471** |
| Unlabeled raw sources | **7** (`26,035` raw records/PDFs) |
| Duplicate `sample_id`s | **0** |
| Conflicting labels | **0** |
| Missing/empty output files | **0** |
| Train/Val/Test group leakage | **PASSED (0 overlaps)** |
| Original downloaded files modified | **0** |

---

## 2. Class, Modality & Domain Distributions (Actual Inspected Counts)

- **Class Distribution:** `POOR_QUALITY: 1,240`, `MEDIUM_QUALITY: 1,231`, `HIGH_QUALITY: 1,222`.
- **Modality Distribution:** `PDF: 3,639` (`98.54%`), `CSV: 54` (`1.46%` — representing 54 partition-level datasets totaling `124,008` clean+corrupted CSV rows).
- **Domain Distribution:** `Receipts / Invoices: 3,639`, `Banking / Transactions: 18`, `Retail Store Sales: 18`, `Cafe / POS Sales: 18`.
- **Defect / Transformation Distribution:** `CLEAN_BASELINE: 1,222`, `T_PDF_MED_PARTIAL_OCR: 1,213`, `T_PDF_POOR_UNREADABLE: 1,213`, `T_TAB_MED_MISSING: 9`, `T_TAB_MED_SENTINEL_FMT: 9`, `T_TAB_POOR_HIGH_MISSING: 9`, `T_TAB_POOR_DUP_ARITH: 9`, `T_TAB_POOR_SCHEMA_TYPE: 9`.

---

## 3. Identified Corpus Gaps

1. **Modality Imbalance:** `PDF` accounts for `3,639` document samples while `CSV` has `54` batch samples; `XLSX`, `JSON`, `DOCX`, `TXT`, and `PNG`/`JPG` have **0** samples.
2. **Domain Imbalance:** Heavy concentration in Receipts/Invoices and Retail/Banking; missing HR, Healthcare, Logistics, IT Logs, and Policy/Legal documents.

# EDQI Training Readiness Report

**Audit Date:** 2026-12-28  
**Target:** Option A — General-Purpose Multi-Format EDQI ML Model (`CSV`, `XLSX`, `JSON`, `PDF`, `DOCX`, `TXT`, `PNG`, `JPG`)

---

## 1. Executive Verdict

**Is the combined corpus ready for genuine ML model training today?**  
**No.** While the 5 downloaded datasets provide strong raw material for **CSV** (`46,664` rows across 4 datasets) and **PDF** (`1,252` files), the corpus is **not yet ready for Option A general-purpose ML training** for two decisive reasons:

1. **Zero Ground-Truth Quality Labels:** None of the 5 datasets contain `HIGH_QUALITY` / `MEDIUM_QUALITY` / `POOR_QUALITY` labels or defect annotations.
2. **Five Missing File Modalities:** `XLSX`, `JSON`, `DOCX`, enterprise `TXT`, and standalone `PNG`/`JPG` images have **zero** source files in `backend/EDQI New Dataset/`.

---

## 2. Duplication & Leakage Audit

- **No overlap with `AB_NYC_2019.csv`:** All 5 new datasets are in retail/cafe/e-commerce/banking/receipts domains, completely distinct from Airbnb NYC listings.
- **Cross-dataset overlap found:**
  - `dirty_cafe_sales.csv` and `retail_store_sales.csv` share `11` `Transaction ID` strings (`TXN_xxxxxxx`), though they are distinct schemas (8 vs 11 columns).
  - Inside `Dirty_Iranian_Transactions`: `trx-10k.csv` repeats `id` `1`–`100` (`9,901` duplicate keys), whereas `trx-extra-10k.csv` has `10,000` unique `id`s (`1`–`10000`) and `0` exact row overlap with `trx-10k.csv`.
  - `us-shein-appliances-3987.csv` contains `209` exact duplicate rows internally.
- **Leakage Prevention Rule:** Group and split **by original source dataset/document ID** *before* generating any corrupted variants, and attach provenance metadata (`original_dataset_id`, `original_record_id`, `source_file`, `corruption_type`, `transformation_history`, `label_provenance`) to every derived sample.

---

## 3. Recommendations (Phased Action Plan)

1. **Retain:**
   - `dirty_cafe_sales.csv`, `retail_store_sales.csv`, `trx-extra-10k.csv`, `trx-10k.csv`, `trx-99.csv`, `us-shein-appliances-3987.csv` (for CSV domain).
   - `Scanned_Receipts` (`1,252` PDFs, for PDF + OCR-PDF domain).
2. **Exclude from Training:**
   - `trx.csv` (4 rows — retain only as a tiny unit-test fixture).
   - `README.md`, `LICENSE.md`, `index.txt` inside `Scanned_Receipts` (metadata only, not document-quality samples).
3. **Additional Source Data Required (Kaggle / Public / Internal):**
   - **Domains underrepresented:** HR/employee records, healthcare/clinical, supply-chain/logistics, IT/system logs, enterprise policy/legal documents.
   - **Modalities missing:** `XLSX` workbooks, `JSON` nested datasets, `DOCX` documents, `TXT` prose/log documents, and `PNG`/`JPG` document/receipt images.
4. **Synthetic Defect Generation & Labeling Required:**
   - Yes. Because zero ground-truth labels exist, controlled defect injection from clean baselines + independent verification (without using `QualityScoreCalculator`) is mandatory.
5. **Independent Source Datasets per Domain:**
   - Retail/E-commerce: 3 CSV datasets (`dirty_cafe_sales`, `retail_store_sales`, `us-shein-appliances`) + 1 PDF dataset (`Scanned_Receipts`).
   - Banking/Transactions: 1 dataset family (`Dirty Iranian Transactions`).
   - All other enterprise domains & 5 non-CSV/PDF modalities: 0 datasets.
6. **Prototype Readiness:**
   - Sufficient to prototype a **CSV + PDF feature extraction pipeline** once independent labels are designed, **not** sufficient for full Option A multi-modal model training until missing modalities and ground-truth labels are added.

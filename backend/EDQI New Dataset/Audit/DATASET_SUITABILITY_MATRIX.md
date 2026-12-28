# Dataset Suitability Matrix — `backend/EDQI New Dataset/`

**Audit Date:** 2026-12-28

---

## 1. Per-Dataset Suitability Classification

| Dataset | Records / Files | Domain | Format | Existing Defects | Existing Labels | Training Suitability | Required Preparation |
|---|---|---|---|---|---|---|---|
| `dirty_cafe_sales.csv` | 10,000 rows | Retail / Cafe POS | CSV | Blanks (`Location` 32.65%, `Payment Method` 25.79%), `ERROR`/`UNKNOWN` sentinels across 7 cols | None | **Needs Preparation** | Normalize sentinels, build clean baseline, apply controlled defect injection + independent labels |
| `retail_store_sales.csv` | 12,575 rows | Retail Store Sales | CSV | Blanks (`Discount Applied` 33.39%, `Item` 9.65%, numeric cols ~4.8%) | None | **Needs Preparation** | Impute/filter clean baseline, apply controlled defect injection + independent labels |
| `Dirty Iranian Transactions` (`trx-extra-10k.csv`, `trx-10k.csv`, `trx-99.csv`, `trx.csv`) | 20,103 rows (4 CSVs) | Banking / Payment Transactions | CSV | `trx-10k`: 9,901 dup keys, `'nan'` sentinels, 1,204 negative amounts, 295 outliers, 192 whitespace; `trx-99`: mixed dates, typos; `trx-extra-10k`: clean | None | **Needs Preparation** | Deduplicate/exclude `trx.csv` (4 rows), pair `trx-extra-10k.csv` clean baseline with controlled/verified dirty variants and independent labels |
| `us-shein-appliances-3987.csv` | 3,986 rows | E-Commerce Web Scrape | CSV | 209 exact dup rows, 86–99% blank columns, `$`/`%` string formatting, no PK | None | **Needs Preparation** | Useful mainly as a structural-sparsity & duplicate-row stress case; needs schema cleanup & independent labels |
| `Scanned Receipts` (`Scanned Receipts Dataset.zip`) | 1,252 PDFs (+3 metadata files) | Global Receipts / Invoices | PDF (1,213 text + 39 image-only) | 39 image-only scans requiring OCR; varied receipt layouts & languages | None | **Needs Preparation** | Run OCR/PDF extraction profiling, add controlled PDF/OCR degradations (blur, truncation, missing text) + independent labels |

*(Note: `trx.csv` (4 rows) inside `Dirty Iranian Transactions` is too small for training on its own and should be excluded or merged only as a unit-test fixture.)*

---

## 2. Modality Coverage Table

| File Modality | Available Source Datasets (`EDQI New Dataset/`) | Quality Dimensions Covered | Remaining Gaps |
|---|---|---|---|
| **CSV** | `dirty_cafe_sales.csv`, `retail_store_sales.csv`, `us-shein-appliances-3987.csv`, `Dirty Iranian Transactions` (`trx-10k`, `trx-99`, `trx-extra-10k`) | Completeness, Validity, Consistency, Uniqueness, Timeliness | Zero ground-truth quality labels; heavy bias toward retail/payments |
| **XLSX** | **None (0 files)** | None | Need multi-sheet Excel workbooks with formulas, merged cells, and clean/dirty variants |
| **JSON** | **None (0 files)** | None | Need nested JSON API/config/event payloads with schema drift and missing/type-mismatched keys |
| **PDF** | `Scanned Receipts` (1,252 PDFs: 1,213 text-layer, 39 image-only) | Content extraction coverage, OCR extractability, structural consistency | Only receipts/invoices; missing multi-page enterprise reports/policies/tables; zero quality labels |
| **DOCX** | **None (0 files)** | None | Need structured Word documents (reports, proposals, policies) with clean and degraded sections |
| **TXT** | **None** (only 3 metadata files `README.md`, `LICENSE.md`, `index.txt` in `Scanned_Receipts`) | None | Need unstructured/semi-structured enterprise text logs, notes, and policy `.txt` files |
| **Images (PNG/JPG)** | **None (0 standalone images)** (only 39 image-only PDFs inside `Scanned_Receipts`) | None directly | Need standalone PNG/JPG document scans, forms, and receipts at varied DPI/blur/noise levels |

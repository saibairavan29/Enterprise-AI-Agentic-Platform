# Dataset Quality Profiling — `backend/EDQI New Dataset/`

**Audit Date:** 2026-12-28  
**Profiling Scope:** Full-file profiling across all 7 CSVs (`46,664` rows) and all `1,252` PDFs.

---

## 1. CSV Quality Profiling Matrix

| Dataset | Rows | Cols | Exact Dup Rows | Dup Business Keys | Blank Cells / Sentinel Issues | Format / Validity / Outlier Issues |
|---|---:|---:|---:|---:|---|---|
| `dirty_cafe_sales.csv` | 10,000 | 8 | 0 | 0 (`Transaction ID`) | Blanks: `Location` 32.65%, `Payment Method` 25.79%, `Item` 3.33%, `Price Per Unit` 1.79%, `Total Spent` 1.73%, `Transaction Date` 1.59%, `Quantity` 1.38%. Sentinels (`ERROR`, `UNKNOWN`): 292–358 per column across 7 columns. | `Total Spent` has 259 IQR outliers (max `25.0`); `Transaction Date` is `YYYY-MM-DD` for all 9,540 non-sentinel dates. |
| `retail_store_sales.csv` | 12,575 | 11 | 0 | 0 (`Transaction ID`) | Blanks: `Discount Applied` 33.39% (`4,199`), `Item` 9.65% (`1,213`), `Price Per Unit` 4.84% (`609`), `Quantity` 4.80% (`604`), `Total Spent` 4.80% (`604`). No `ERROR`/`UNKNOWN` sentinels. | `Total Spent` has 60 IQR outliers (max `410.0`); `Transaction Date` 100% valid `YYYY-MM-DD`. |
| `us-shein-appliances-3987.csv` | 3,986 | 8 | **209** | No PK | Extreme sparsity: `goods-title-link--jump` & `href` 99.0% blank, `rank-title` & `rank-sub` 85.98% blank, `selling_proposition` 65.86% blank, `discount` 38.31% blank, `goods-title-link` 1.0% blank. | `price` stored as `$` string with 401 IQR outliers (`$0.50`–`$2,399.99`); `discount` stored as `-XX%` string. |
| `trx-10k.csv` | 10,000 | 6 | 0 | **9,901** (`id` has 99 unique) | String `'nan'` sentinels: `card_type` 311, `city` 116. 0 empty strings. | `city` has 192 leading/trailing whitespace values; `amount` has `1,204` negatives (`-999999`), `981` zeros, `295` IQR outliers (`9999999999`). |
| `trx-99.csv` | 99 | 6 | 0 | 0 (`id`) | Blanks: `time` 7.07%, `card_type` 3.03%, `amount` 2.02%, `city` 1.01%. | Mixed date formats (`76/92` parseable); 1 non-numeric `amount`; `12` negative amounts, `9` zeros, `3` IQR outliers (`9999999999`); `2` whitespace values in `city`; typos (`MastCard`, `ThRan`). |
| `trx-extra-10k.csv` | 10,000 | 10 | 0 | 0 (`id`) | **0 blanks, 0 sentinels.** | **0 negative amounts, 0 IQR outliers, 0 whitespace issues, 100% valid `YYYY-MM-DD HH:MM:SS` timestamps.** |
| `trx.csv` | 4 | 6 | 0 | 0 (`id`) | `time` 25.0% blank (1/4). | `Vsa` typo, `TEHRAN`/`Tehran` case inconsistency, `0` amount. |

---

## 2. Encoding, BOM & Structural Hygiene

- **BOM:** `0` of 7 CSVs have a UTF-8 BOM.
- **Encoding:** All 7 CSVs decode cleanly as UTF-8.
- **Column Name Whitespace:** `0` columns across all 7 CSVs have leading/trailing whitespace.
- **Empty Rows / Empty Columns:** `0` completely empty rows and `0` completely empty columns across all 7 CSVs.

---

## 3. PDF Quality Profiling (`Scanned_Receipts`, 1,252 PDFs)

- **File Count:** `1,252` PDFs (`256,051,074` bytes total).
- **Corrupt / Unreadable PDFs:** `0`
- **Empty-Page PDFs (no text and no image):** `0`
- **Text-Layer Availability:** `1,213` PDFs (`96.88%`) contain extractable text (>20 chars); `39` PDFs (`3.12%`) are image-only scans requiring OCR.
- **Observed Quality Diversity:** Mix of multi-page digital receipts (e.g., hotel/flight invoices), single-page thermal receipt scans, rotated/low-contrast scans, and multilingual text (`de`, `en`, `fr`, `zh`, `es`, `nl`, etc.).

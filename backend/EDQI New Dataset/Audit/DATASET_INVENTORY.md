# Dataset Inventory — `backend/EDQI New Dataset/`

**Audit Date:** 2026-12-28  
**Source Directory:** `C:\Final Year Project\Enterprise-AI-Agentic-Platform-main\backend\EDQI New Dataset`  
**Extraction Root:** `C:\Final Year Project\Enterprise-AI-Agentic-Platform-main\backend\EDQI New Dataset\Extracted`

---

## 1. Downloaded Files Inventory

All 5 originally downloaded files were preserved untouched in `backend/EDQI New Dataset/`.

| Dataset Name | Original Filename | File Format | File Size (Bytes) | Archive Status | Extraction Status | Extracted Location |
|---|---|---|---:|---|---|---|
| Cafe Sales (Dirty) | `dirty_cafe_sales.csv` | CSV | 550,305 | Uncompressed | Not required | `backend/EDQI New Dataset/dirty_cafe_sales.csv` |
| Retail Store Sales | `retail_store_sales.csv` | CSV | 1,192,883 | Uncompressed | Not required | `backend/EDQI New Dataset/retail_store_sales.csv` |
| US Shein Appliances | `us-shein-appliances-3987.csv` | CSV | 748,344 | Uncompressed | Not required | `backend/EDQI New Dataset/us-shein-appliances-3987.csv` |
| Dirty Iranian Transactions | `Dirty Iranian Transactions Dataset.zip` | ZIP (contains 4 CSVs) | 355,007 | Extracted | Success | `backend/EDQI New Dataset/Extracted/Dirty_Iranian_Transactions/` |
| Scanned Receipts | `Scanned Receipts Dataset.zip` | ZIP (contains 1,252 PDFs, 2 MD, 1 TXT) | 184,497,746 | Extracted | Success | `backend/EDQI New Dataset/Extracted/Scanned_Receipts/` |

---

## 2. ZIP Extraction Verification Summary

Both ZIP archives were checked with `zipfile.ZipFile.testzip()`, path-traversal validation (`..` and drive-letter rejection), encryption flag inspection, and byte-level size verification.

| Archive | Total Entries | Extracted Files | Expected Uncompressed Bytes | Actual Extracted Bytes | Nested ZIPs | Corrupt / Encrypted / Unsafe Entries |
|---|---:|---:|---:|---:|---:|---:|
| `Dirty Iranian Transactions Dataset.zip` | 4 | 4 | 1,285,212 | 1,285,212 | 0 | 0 |
| `Scanned Receipts Dataset.zip` | 1,500+ (incl. dirs) | 1,255 | 256,051,074 | 256,051,074 | 0 | 0 |

---

## 3. Extracted Files Breakdown

### 3.1 `Extracted/Dirty_Iranian_Transactions/` (4 CSV files)

| Filename | Format | Size (Bytes) | Records | Columns |
|---|---|---:|---:|---:|
| `trx.csv` | CSV | 199 | 4 | 6 |
| `trx-99.csv` | CSV | 4,569 | 99 | 6 |
| `trx-10k.csv` | CSV | 521,063 | 10,000 | 6 |
| `trx-extra-10k.csv` | CSV | 759,381 | 10,000 | 10 |

### 3.2 `Extracted/Scanned_Receipts/` (1,255 files)

| File Type | Count | Notes |
|---|---:|---|
| `.pdf` / `.PDF` | 1,252 | Organized under `year/country/category/` (2017–2020+; `de`, `ca`, `cn`, `us`, `fr`, `ee`, `es`, `hk`, `lt`, `nl`, `se`, etc.). 1,213 text-layer PDFs, 39 image-only PDFs, 0 corrupt. |
| `.md` | 2 | `README.md` (193 bytes, CC0 public domain), `LICENSE.md` (6,977 bytes) |
| `.txt` | 1 | `index.txt` (47,767 bytes, 1,253 lines listing all 1,252 PDF paths) |

### 3.3 Format Coverage Check
- **Present:** CSV (7 files, 46,664 total rows), PDF (1,252 files), MD/TXT metadata (3 files).
- **Absent:** XLSX/XLS (0), JSON (0), DOCX (0), standalone PNG/JPG images (0), enterprise prose TXT (0).

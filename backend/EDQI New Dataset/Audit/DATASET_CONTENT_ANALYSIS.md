# Dataset Content Analysis — `backend/EDQI New Dataset/`

**Audit Date:** 2026-12-28

---

## 1. Standalone CSV Datasets

### 1.1 `dirty_cafe_sales.csv`
- **Shape:** 10,000 rows × 8 columns (`550,305` bytes, UTF-8, no BOM).
- **Columns:** `Transaction ID`, `Item`, `Quantity`, `Price Per Unit`, `Total Spent`, `Payment Method`, `Location`, `Transaction Date`.
- **Candidate Primary Key:** `Transaction ID` (`10,000` unique non-empty values, 0 duplicates).
- **Sample Values:** `TXN_1961373 | Coffee | 2 | 2.0 | 4.0 | Credit Card | Takeaway | 2023-09-08`.
- **Arithmetic Consistency:** `Quantity * Price Per Unit == Total Spent` holds for all `8,544` rows where all three columns are numeric (`0` mismatches).

### 1.2 `retail_store_sales.csv`
- **Shape:** 12,575 rows × 11 columns (`1,192,883` bytes, UTF-8, no BOM).
- **Columns:** `Transaction ID`, `Customer ID`, `Category`, `Item`, `Price Per Unit`, `Quantity`, `Total Spent`, `Payment Method`, `Location`, `Transaction Date`, `Discount Applied`.
- **Candidate Keys:** `Transaction ID` (`12,575` unique, 0 duplicates); `Customer ID` (`25` unique customers).
- **Arithmetic Consistency:** `Quantity * Price Per Unit == Total Spent` holds for all `11,362` rows where all three columns are numeric (`0` mismatches).

### 1.3 `us-shein-appliances-3987.csv`
- **Shape:** 3,986 rows × 8 columns (`748,344` bytes, UTF-8, no BOM).
- **Columns:** `goods-title-link--jump`, `goods-title-link--jump href`, `rank-title`, `rank-sub`, `price`, `discount`, `selling_proposition`, `goods-title-link`.
- **Structure:** Web-scraped e-commerce product listing. No primary key column; product URLs and titles are split across `goods-title-link--jump` (only 40 non-empty) and `goods-title-link` (3,946 non-empty).
- **Numeric Strings:** `price` formatted as `$2.03`–`$2399.99`; `discount` formatted as `-1%` to `-88%`.

---

## 2. `Extracted/Dirty_Iranian_Transactions/` (4 CSV Files)

### 2.1 `trx.csv`
- **Shape:** 4 rows × 6 columns (`199` bytes, UTF-8).
- **Columns:** `status`, `time`, `card_type`, `city`, `amount`, `id`.
- **Purpose:** Tiny 4-row sample showing dirty patterns (`Vsa` typo, `TEHRAN` vs `Tehran`, `0` amount, missing `time`).

### 2.2 `trx-99.csv`
- **Shape:** 99 rows × 6 columns (`4,569` bytes, UTF-8).
- **Columns:** `status`, `time`, `card_type`, `city`, `amount`, `id`.
- **Key:** `id` has `99` unique values (`1`–`100`).
- **Content:** Mixed timestamp formats (`DD:DD DDDD-DD-DD`, `DD-DD-DDDD DD-DD`, `Dpm DDDD/DD/DD`, `DD:DD`), misspelled card/city names (`MastCard`, `ThRan`, `karaj`), negative/extreme amounts (`-999999` to `9999999999`).

### 2.3 `trx-10k.csv`
- **Shape:** 10,000 rows × 6 columns (`521,063` bytes, UTF-8).
- **Columns:** `status`, `time`, `card_type`, `city`, `amount`, `id`.
- **Key:** `id` only has `99` unique values (`1`–`100`), creating **9,901 duplicate business keys**.
- **Content:** ISO-like timestamps (`DDDD-DD-DD DD:DD:DD`), string `'nan'` sentinels in `card_type` (311) and `city` (116), whitespace in `city` (192), negative/extreme `amount` (`-999999` to `9999999999`).

### 2.4 `trx-extra-10k.csv`
- **Shape:** 10,000 rows × 10 columns (`759,381` bytes, UTF-8).
- **Columns:** `id`, `status`, `time`, `card_type`, `city`, `amount`, `fees`, `discount`, `balance_before`, `is_weekend`.
- **Key:** `id` (`1`–`10000`, `10,000` unique, 0 duplicates).
- **Content:** Clean synthetic banking/payment transactions (`0` blanks, `0` sentinels, `0` negative amounts, `100%` valid `YYYY-MM-DD HH:MM:SS` timestamps).

---

## 3. `Extracted/Scanned_Receipts/` (1,252 PDFs + 3 Metadata Files)

- **Metadata Files:**
  - `README.md` (193 bytes): States CC0 public domain personal receipts collected worldwide (`kaggle.com/jenswalter/receipts`).
  - `LICENSE.md` (6,977 bytes): CC0 1.0 Universal Public Domain Dedication.
  - `index.txt` (47,767 bytes): 1,253-line manifest of all 1,252 PDF relative paths.
- **PDF Corpus (`1,252` files, `256,051,074` bytes total):**
  - Inspected via PyMuPDF (`fitz`) across all 1,252 files:
  - **Corrupt PDFs:** `0`
  - **Empty-page PDFs:** `0`
  - **Text-layer PDFs (>20 chars extracted):** `1,213` (96.88%)
  - **Image-only PDFs (require OCR):** `39` (3.12%)
  - **Domain/Languages:** Multi-country receipts (`de`, `ca`, `cn`, `us`, `fr`, `ee`, `es`, `hk`, `lt`, `nl`, `se`, etc.) across categories (`public transport`, `restaurant`, `hotel`, `retail`, `cafe`, `flights`, `taxi`, `tourist attraction`).

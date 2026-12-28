# Baseline Verification — `backend/EDQI New Dataset/`

**Verification Date:** 2026-12-28  
**Scope:** Independent re-verification of all 5 source datasets before any corpus generation.

---

## 1. Baseline Classification Summary

| Dataset | Source File(s) | Total Source Units | Verified Clean Units | Classification | Verification Evidence |
|---|---|---:|---:|---|---|
| Dirty Iranian Transactions (Clean Split) | `Extracted/Dirty_Iranian_Transactions/trx-extra-10k.csv` | 10,000 rows | 10,000 rows | **Verified clean baseline** | `10,000` unique `id`s, `0` exact dups, `0` blanks/sentinels, `10,000` valid timestamps, `0` negative `amount`/`fees`/`discount`/`balance_before`, `0` `balance_before < amount`. *(Note: `is_weekend` is synthetically independent of day-of-week and not treated as a defect.)* |
| Retail Store Sales | `retail_store_sales.csv` | 12,575 rows | 7,579 rows | **Partially clean baseline** | `7,579` rows pass strict all-11-column non-null/non-sentinel checks, valid `YYYY-MM-DD` dates, positive numeric values, and `Quantity * Price Per Unit == Total Spent` (`0` mismatches). Remaining `4,996` rows kept `UNLABELED`. |
| Dirty Cafe Sales | `dirty_cafe_sales.csv` | 10,000 rows | 3,089 rows | **Partially clean baseline** | `3,089` rows pass strict all-8-column non-null/non-sentinel checks (no `ERROR`/`UNKNOWN`), valid `YYYY-MM-DD` dates, positive numeric values, and `Quantity * Price Per Unit == Total Spent`. Remaining `6,911` rows kept `UNLABELED`. |
| Scanned Receipts | `Extracted/Scanned_Receipts/*.pdf` | 1,252 PDFs | 1,213 PDFs | **Partially clean baseline** | `1,213` PDFs have `>= 100` extractable text characters via PyMuPDF and `0` corrupt pages. Remaining `39` image-only PDFs (`<= 20` chars) kept `UNLABELED`. |
| US Shein Appliances | `us-shein-appliances-3987.csv` | 3,986 rows | 0 | **Dirty source only** | `209` exact duplicate rows, `99.0%` blank `goods-title-link--jump`, `85.98%` blank `rank-*`, no primary key. No clean baseline manufactured. |
| Dirty Iranian Transactions (Dirty Files) | `trx-10k.csv`, `trx-99.csv`, `trx.csv` | 10,103 rows | 0 | **Dirty source only / Unsuitable (`trx.csv`)** | `trx-10k` has `9,901` duplicate keys & `1,204` negative amounts; `trx-99` has mixed dates & typos; `trx.csv` has only 4 rows. Kept `UNLABELED`. |

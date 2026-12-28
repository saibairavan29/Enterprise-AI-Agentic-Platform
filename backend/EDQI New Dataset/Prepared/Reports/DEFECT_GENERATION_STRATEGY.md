# Defect Generation Strategy — `backend/EDQI New Dataset/Prepared/`

**Seed:** `20261228` (deterministic `random.Random(20261228)`)  
**Machine-Readable Catalog:** `Prepared/Manifests/transformations_manifest.json`

---

## 1. Design Principles

1. **Originals Untouched:** No source CSV or PDF is ever modified.
2. **Partition-First:** Source groups are split into `train` / `val` / `test` *before* any corruption is applied.
3. **Reproducible Rules:** Every transformation has a deterministic rule, fixed seed, and recorded transformation stats.

---

## 2. Tabular CSV Transformations

Applied independently within each partition (`train`, `val`, `test`) of `trx_extra_10k` (`10,000` clean rows), `retail_store_sales` (`7,579` clean rows), and `dirty_cafe_sales` (`3,089` clean rows):

| Transformation ID | Defect Categories | Severity | Target Label | Exact Deterministic Rule |
|---|---|---|---|---|
| `CLEAN_BASELINE` | None | `NONE` | `HIGH_QUALITY` | Unmodified verified clean baseline partition. |
| `T_TAB_MED_MISSING` | `MISSING_VALUES` | `MEDIUM` | `MEDIUM_QUALITY` | 15% random cell blanking (`""`) across non-ID columns. |
| `T_TAB_MED_SENTINEL_FMT` | `SENTINEL_VALUES`, `WHITESPACE_FORMATTING`, `INVALID_DATE_FORMAT` | `MEDIUM` | `MEDIUM_QUALITY` | 10% `ERROR`/`UNKNOWN` sentinels, 8% leading/trailing whitespace padding, 25% `DD/MM/YYYY` date reformatting. |
| `T_TAB_POOR_HIGH_MISSING` | `MISSING_VALUES`, `SENTINEL_VALUES` | `HIGH` | `POOR_QUALITY` | 45% random cell blanking + 15% `ERROR`/`nan`/`UNKNOWN` sentinel injection across non-ID columns. |
| `T_TAB_POOR_DUP_ARITH` | `DUPLICATE_RECORDS`, `DUPLICATE_BUSINESS_KEYS`, `ARITHMETIC_INCONSISTENCY`, `INVALID_NUMERIC_VALUES` | `HIGH` | `POOR_QUALITY` | 25% duplicated rows (preserving business keys) + 20% negative numeric amounts (`-999.0` / `-999999`) + 15% invalid dates (`99-99-9999`). |
| `T_TAB_POOR_SCHEMA_TYPE` | `INVALID_DATA_TYPES`, `MISSING_VALUES`, `DUPLICATE_RECORDS` | `HIGH` | `POOR_QUALITY` | 20% duplicated rows + 30% non-numeric strings (`INVALID_NUM`, `abc`, `N/A`) in numeric columns + 25% missing non-ID fields. |

---

## 3. Receipt PDF Transformations

Applied to extracted text representations (`Prepared/Clean/clean_scanned_receipts_extracted.jsonl`) of the `1,213` verified text-layer PDFs:

| Transformation ID | Defect Categories | Severity | Target Label | Exact Deterministic Rule |
|---|---|---|---|---|
| `T_PDF_MED_PARTIAL_OCR` | `OCR_DEGRADATION`, `MISSING_RECEIPT_INFO` | `MEDIUM` | `MEDIUM_QUALITY` | Drop header line (`line[0]`) and 30% of remaining text lines (`rng.random() < 0.30`). |
| `T_PDF_POOR_UNREADABLE` | `UNREADABLE_TEXT`, `EXTRACTION_FAILURE`, `STRUCTURAL_INCONSISTENCY` | `HIGH` | `POOR_QUALITY` | Truncate extracted text to `<= 15` characters (`min(15, len // 15)`), simulating >85% OCR/extraction failure. |

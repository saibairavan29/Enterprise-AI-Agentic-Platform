# Dataset Preparation Report — `backend/EDQI New Dataset/Prepared/`

**Preparation Date:** 2026-12-28  
**Random Seed:** `20261228`

---

## 1. Directory Structure Created

- `Prepared/Clean/`: Clean CSV baselines (`clean_trx_extra_10k.csv`, `clean_retail_store_sales.csv`, `clean_cafe_sales.csv`, plus per-partition splits) and `clean_scanned_receipts_extracted.jsonl` (`1,213` PDFs).
- `Prepared/Corrupted/`: `45` corrupted CSV partition files (`3` datasets × `3` partitions × `5` transforms) and `corrupted_scanned_receipts_variants.jsonl` (`2,426` degraded PDF records).
- `Prepared/Labels/`: `ground_truth_labels.csv` (`3,693` labeled samples) and `unlabeled_raw_sources.csv` (`7` unlabeled raw sources).
- `Prepared/Manifests/`: `source_records_manifest.json`, `transformations_manifest.json`, `partitions_manifest.json`, `labels_manifest.json`, `validation_summary.json`.
- `Prepared/Reports/`: 7 preparation and validation reports.

---

## 2. Corpus Counts

| Metric | Count |
|---|---:|
| Total Labeled Samples | 3,693 |
| Clean (`HIGH_QUALITY`) Samples | 1,222 (1,213 PDFs + 9 CSV partition batches covering 20,668 clean rows) |
| Corrupted Samples | 2,471 (2,426 PDFs + 45 CSV partition batches) |
| `MEDIUM_QUALITY` Samples | 1,231 |
| `POOR_QUALITY` Samples | 1,240 |
| `UNLABELED` Raw Sources | 7 sources (26,035 raw records/PDFs) |

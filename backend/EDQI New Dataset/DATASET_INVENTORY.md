# EDQI New Dataset — Verified Inventory & SHA-256 Registry

**Generated:** 2026-12-29 | **Total Files on Disk:** 1,459 | **Confirmed Temp/Cache Deleted:** 0

## Corpus Summary

- **Extracted Scanned Receipts (PDF):** 1255 files (includes 90 SHA-256 duplicate pairs documented in Prepared/Manifests/pdf_duplicates_manifest.csv, preserved for provenance).
- **Prepared Clean Baselines:** 36 files (Prepared/Clean/).
- **Prepared Controlled Corrupted Variants:** 115 files (Prepared/Corrupted/).
- **Ground Truth Corpus (Prepared/Labels/ground_truth_labels.csv):** 3,513 total samples (1,153 CLEAN_BASELINE, 2,360 controlled corrupted variants across 11 original_dataset_id sources and 5 formats: PDF 3,369, CSV 90, XLSX 18, JSON 18, TXT 18).
  - **Task A (Data Quality):** 126 labeled samples (HIGH_QUALITY: 24, MEDIUM_QUALITY: 42, POOR_QUALITY: 60) across 8 sources; split 	rain: 42, al: 42, 	est: 42.
  - **Task B (Extraction Quality):** 3,387 labeled samples (HIGH_QUALITY: 1,129, MEDIUM_QUALITY: 1,129, POOR_QUALITY: 1,129) across 3 sources; split 	rain: 2,364, al: 510, 	est: 513.

## Primary Files & SHA-256 Inventory

| Dataset name | Format | Records/lines | Columns/features | Purpose | Labels | Partition | SHA-256 | Status | Referenced by |
|---|---|---:|---:|---|---|---|---|---|---|
| Dirty Iranian Transactions Dataset.zip | ZIP | N/A | N/A | Source / Archive | Source/Unlabeled | Original / Root | 6d5710ccb2f27285... (6d5710ccb2f272851f98fe1755889d968c388d354abc306bcb5c234df1426cda) | Active | Original Source Archive |
| Scanned Receipts Dataset.zip | ZIP | N/A | N/A | Source / Archive | Source/Unlabeled | Original / Root | 243aa493302ecf04... (243aa493302ecf04efc6a88ad3e2bd54a1946ae86bcaf0567e84b72a946d5232) | Active | Original Source Archive |
| dirty_cafe_sales.csv | CSV | 10000 | 8 | Source / Archive | Source/Unlabeled | Original / Root | e223ddd46fa4d0f3... (e223ddd46fa4d0f35260ac50b0d1af8d8810f5f03d604385afffcba2b2407ab8) | Active | Original Source Archive |
| retail_store_sales.csv | CSV | 12575 | 11 | Source / Archive | Source/Unlabeled | Original / Root | 79181a5ac74a35db... (79181a5ac74a35dbf65063c3850c05183fdb7a15734859b2d8ac272c8b204a93) | Active | Original Source Archive |
| us-shein-appliances-3987.csv | CSV | 3986 | 8 | Source / Archive | Source/Unlabeled | Original / Root | b606455b4acd0971... (b606455b4acd09718921bc8b6bc3b73ee295e129b59aef7d6d318f6ea3d3365e) | Active | Original Source Archive |
| Expanded_Sources\download_manifest.json | JSON | 7 | 8 | Expanded Source | Source/Unlabeled | Source | b9900a3f698713e4... (b9900a3f698713e4f614eea78d3f4530a25eb049964e5acf67686c2f1cbc4217) | Active | Universal Corpus / Pipeline |
| Expanded_Sources\healthcare_heart_cleveland.csv | CSV | 302 | 14 | Expanded Source | Source/Unlabeled | Source | a74b7efa387bc9d1... (a74b7efa387bc9d108d7d0115d831fe9b414b29ae7124f331b622b4efa0427c8) | Active | Universal Corpus / Pipeline |
| Expanded_Sources\hr_ibm_attrition.csv | CSV | 1470 | 35 | Expanded Source | Source/Unlabeled | Source | a5c31e38bd7fafc9... (a5c31e38bd7fafc9bc333884eb181b06b41b8e5e488e8f7ccb27199fb3be7659) | Active | Universal Corpus / Pipeline |
| Expanded_Sources\it_logs_bgl_sample.txt | TXT | 2000 | N/A | Expanded Source | Source/Unlabeled | Source | 2a819ea540909db6... (2a819ea540909db682005c9cf948387a40729b5c2e9f19d430e29ce704825496) | Active | Universal Corpus / Pipeline |
| Expanded_Sources\it_logs_hdfs_sample.txt | TXT | 2000 | N/A | Expanded Source | Source/Unlabeled | Source | 7c967000980c086e... (7c967000980c086ed55fa6544ba4f05fe66d44622795e890c68caf8bbb635035) | Active | Universal Corpus / Pipeline |
| Expanded_Sources\json_movies_vega.json | JSON | 3201 | 16 | Expanded Source | Source/Unlabeled | Source | e63c499759e3b07b... (e63c499759e3b07b49563e036f55290f87feb56def8703ec049ca305ab1523d3) | Active | Universal Corpus / Pipeline |
| Expanded_Sources\json_nobel_prizes.json | JSON | 1 | 1 | Expanded Source | Source/Unlabeled | Source | f497495ad4c4eb49... (f497495ad4c4eb49ee6bbd5802c7f9f125251431c1257bf438d99e46c761e14e) | Active | Universal Corpus / Pipeline |
| Expanded_Sources\xlsx_sample_financial.xlsx | XLSX | N/A | N/A | Expanded Source | Source/Unlabeled | Source | c3f17156ab7c1925... (c3f17156ab7c192571ecfc742e88c16a4b7243a4d4b4a420fcb68dec44e10196) | Active | Universal Corpus / Pipeline |
| Prepared\Labels\ground_truth_labels.csv | CSV | 3513 | 18 | Ground Truth Labels | See ground_truth_labels.csv | Train/Val/Test | 0cf892155b3f1937... (0cf892155b3f1937dfc6bb971864ed06a74144023385a6eb3b2df2186f2d063f) | Active | Universal Corpus / Pipeline |
| Prepared\Labels\unlabeled_raw_sources.csv | CSV | 10 | 7 | Ground Truth Labels | See ground_truth_labels.csv | Train/Val/Test | 78a6f648d52d3189... (78a6f648d52d31898b61dc3cad0ffc6e00b07065a45c3cfa5662ff76cedd8ee2) | Active | Universal Corpus / Pipeline |
| Prepared\Features\feature_schema_v1.json | JSON | 6 | 6 | Universal Features | See ground_truth_labels.csv | Train/Val/Test | ae4585770cd0052f... (ae4585770cd0052f3b21a0bf3fd6847c13a1ee3567b71078a51e1c8a907ba7ac) | Active | Universal Corpus / Pipeline |
| Prepared\Features\leakage_and_feature_validation.json | JSON | 9 | 9 | Universal Features | See ground_truth_labels.csv | Train/Val/Test | 4467f4c51eb502d2... (4467f4c51eb502d28d146c9502cbfa781eba635bed2cdd1fe3e9ed99e5b41829) | Active | Universal Corpus / Pipeline |
| Prepared\Features\ml_feasibility_and_exploratory_results.json | JSON | 2 | 2 | Universal Features | See ground_truth_labels.csv | Train/Val/Test | 5c1c5925caa45a2d... (5c1c5925caa45a2d9f39c0f664ed485fef07b62d1a713eea247a545712e00b4f) | Active | Universal Corpus / Pipeline |
| Prepared\Features\universal_features_v1.csv | CSV | 3513 | 40 | Universal Features | See ground_truth_labels.csv | Train/Val/Test | ecb82d2e0d874c99... (ecb82d2e0d874c9957539bf5b5cde577d722e322a4f2dd4a1bab60234abd84df) | Active | Universal Corpus / Pipeline |
| Prepared\Manifests\labels_manifest.json | JSON | 8 | 8 | Corpus Manifest | See ground_truth_labels.csv | Metadata | f98878a4f80b0a1e... (f98878a4f80b0a1e38324b6e11449e2f0e485e74929d3acd5533382fa1088621) | Active | Universal Corpus / Pipeline |
| Prepared\Manifests\partitions_manifest.json | JSON | 3 | 3 | Corpus Manifest | See ground_truth_labels.csv | Metadata | 280b40fe4fdb09f8... (280b40fe4fdb09f834b79296ce7e704aa5744598805ef0859acd52f7b7dcd2d5) | Active | Universal Corpus / Pipeline |
| Prepared\Manifests\pdf_duplicates_manifest.json | JSON | 5 | 5 | Corpus Manifest | See ground_truth_labels.csv | Metadata | b3ec75ef0d2a0ce1... (b3ec75ef0d2a0ce109603c3f7f6242bd57cb58eb5caa868ab462114d78b94ce8) | Active | Universal Corpus / Pipeline |
| Prepared\Manifests\source_records_manifest.json | JSON | 2 | 2 | Corpus Manifest | See ground_truth_labels.csv | Metadata | e40cff9c83eb2d9e... (e40cff9c83eb2d9e8236d869281d0a2e051c71870fa9c25143ce3caae6317983) | Active | Universal Corpus / Pipeline |
| Prepared\Manifests\transformations_manifest.json | JSON | 2 | 2 | Corpus Manifest | See ground_truth_labels.csv | Metadata | 648a39eb1ce8b088... (648a39eb1ce8b0885fa106bb0f9e25beed5fcd3acfd62c7e076d3cb7a17e7a53) | Active | Universal Corpus / Pipeline |
| Prepared\Manifests\validation_summary.json | JSON | 13 | 13 | Corpus Manifest | See ground_truth_labels.csv | Metadata | 998993a891676187... (998993a89167618702960f651abc7db19fc1a77c77e85ad22ca5f7506dc3bfb8) | Active | Universal Corpus / Pipeline |

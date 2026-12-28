# Ground-Truth Labeling Guidelines

**Audit Date:** 2026-12-28  
**Label File:** `Prepared/Labels/ground_truth_labels.csv` (`3,693` labeled samples)  
**Unlabeled File:** `Prepared/Labels/unlabeled_raw_sources.csv` (`7` raw sources / `26,035` units)

---

## 1. Anti-Circularity Rule

Target labels are **strictly prohibited** from using:
- `QualityScoreCalculator` outputs or EDQI overall scores/grades.
- Existing Random Forest, XGBoost, or Isolation Forest predictions.
- SHAP values.

Instead, labels are assigned **exclusively** from:
1. Verified clean baseline criteria (`HIGH_QUALITY`, `defect_severity = NONE`), or
2. Known, parameterized defect-injection severity tiers (`MEDIUM_QUALITY` vs `POOR_QUALITY`) with recorded transformation evidence.

---

## 2. Label Definitions

| Ground-Truth Label | Criteria | Count in Prepared Corpus |
|---|---|---:|
| `HIGH_QUALITY` | Verified clean baseline passing all schema, completeness, type, date, and arithmetic/domain checks (`CLEAN_BASELINE`). | 1,222 |
| `MEDIUM_QUALITY` | Moderate controlled defects (15% missingness, 10% sentinels/formatting, or 30% partial OCR line loss) without catastrophic key/schema breakdown. | 1,231 |
| `POOR_QUALITY` | Severe controlled defects (45%+ missingness, 25% duplicate keys + arithmetic/negative violations, 30% type mismatches, or >85% PDF text loss). | 1,240 |
| `UNLABELED` | Existing raw dirty datasets or image-only PDFs lacking independent severity annotations (`unlabeled_raw_sources.csv`). | 26,035 raw units (7 sources) |

---

## 3. Mandatory Traceability Fields

Every row in `Prepared/Labels/ground_truth_labels.csv` retains:
`sample_id`, `partition`, `modality`, `domain`, `original_dataset_id`, `original_file`, `original_record_count`, `source_group_count`, `output_file`, `transformation_id`, `defect_categories`, `defect_severity`, `ground_truth_label`, `labeling_rationale`, `validation_evidence`.

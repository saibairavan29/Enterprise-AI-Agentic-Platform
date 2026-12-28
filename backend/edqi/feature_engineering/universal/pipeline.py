"""Pipeline to build universal feature datasets, validate leakage, and run ML feasibility assessment."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List

import numpy as np
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import (
    balanced_accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
)
from sklearn.tree import DecisionTreeClassifier

from .extractors import UniversalFeatureExtractor
from .schema import FEATURE_COLUMNS, PROVENANCE_COLUMNS, SCHEMA_VERSION, export_schema_json

SEED = 20261228
CLASSES = ["HIGH_QUALITY", "MEDIUM_QUALITY", "POOR_QUALITY"]


def build_feature_dataset(dataset_root: str) -> Dict[str, Any]:
    prepared_dir = os.path.join(dataset_root, "Prepared")
    features_dir = os.path.join(prepared_dir, "Features")
    os.makedirs(features_dir, exist_ok=True)

    labels_path = os.path.join(prepared_dir, "Labels", "ground_truth_labels.csv")
    df_labels = pd.read_csv(labels_path)

    # Preload PDF JSONLs keyed by sample_id for fast O(1) lookup
    pdf_payloads: Dict[str, Dict[str, Any]] = {}
    for rel_jsonl in (
        os.path.join("Clean", "clean_scanned_receipts_extracted.jsonl"),
        os.path.join("Corrupted", "corrupted_scanned_receipts_variants.jsonl"),
    ):
        j_path = os.path.join(prepared_dir, rel_jsonl)
        with open(j_path, "r", encoding="utf-8") as f:
            for line in f:
                obj = json.loads(line)
                pdf_payloads[obj["sample_id"]] = obj

    extractor = UniversalFeatureExtractor()
    rows: List[Dict[str, Any]] = []

    for _, row in df_labels.iterrows():
        sid = str(row["sample_id"])
        fmt = str(row["modality"]).upper()
        src_ds = str(row["original_dataset_id"])
        orig_file = str(row["original_file"])
        src_grp = str(row["original_content_hash"]) if fmt == "PDF" else f"{src_ds}:{row['partition']}"
        part = str(row["partition"])

        if fmt == "PDF":
            payload = pdf_payloads[sid]
            rec = extractor.extract(
                payload,
                sample_id=sid,
                explicit_format="PDF",
                source_dataset=src_ds,
                original_file=orig_file,
                source_group=src_grp,
                partition=part,
            )
        else:
            full_path = os.path.join(dataset_root, str(row["output_file"]))
            rec = extractor.extract(
                full_path,
                sample_id=sid,
                explicit_format=fmt,
                source_dataset=src_ds,
                original_file=orig_file,
                source_group=src_grp,
                partition=part,
            )

        flat = rec.to_flat_dict()
        flat["data_quality_label"] = str(row["data_quality_label"])
        flat["extraction_quality_label"] = str(row["extraction_quality_label"])
        rows.append(flat)

    df_feat = pd.DataFrame(rows)
    feat_csv_path = os.path.join(features_dir, "universal_features_v1.csv")
    df_feat.to_csv(feat_csv_path, index=False)

    schema_json_path = os.path.join(features_dir, "feature_schema_v1.json")
    export_schema_json(schema_json_path)

    # Validate feature dataset & leakage
    pdf_rows = df_feat[df_feat["format"] == "PDF"]
    p_tr = set(pdf_rows[pdf_rows["partition"] == "train"]["source_group"])
    p_va = set(pdf_rows[pdf_rows["partition"] == "val"]["source_group"])
    p_te = set(pdf_rows[pdf_rows["partition"] == "test"]["source_group"])
    pdf_overlaps = [len(p_tr & p_va), len(p_tr & p_te), len(p_va & p_te)]

    validation = {
        "schema_version": SCHEMA_VERSION,
        "total_rows": int(len(df_feat)),
        "unique_sample_ids": int(df_feat["sample_id"].nunique()),
        "extraction_failures": int((df_feat["extraction_failed"] == 1).sum()),
        "format_counts": {str(k): int(v) for k, v in df_feat["format"].value_counts().items()},
        "partition_counts": {str(k): int(v) for k, v in df_feat["partition"].value_counts().items()},
        "pdf_source_group_overlaps": pdf_overlaps,
        "provenance_excluded_from_X": PROVENANCE_COLUMNS,
        "feature_count_in_X": len(FEATURE_COLUMNS),
    }
    with open(os.path.join(features_dir, "leakage_and_feature_validation.json"), "w", encoding="utf-8") as f:
        json.dump(validation, f, indent=2)

    # ML Feasibility & Controlled Exploratory Experiments
    ml_report = {
        "task_a_data_quality": _evaluate_task(df_feat, target_col="data_quality_label", task_name="Task A: Data Quality"),
        "task_b_extraction_quality": _evaluate_task(df_feat, target_col="extraction_quality_label", task_name="Task B: Extraction Quality"),
    }
    with open(os.path.join(features_dir, "ml_feasibility_and_exploratory_results.json"), "w", encoding="utf-8") as f:
        json.dump(ml_report, f, indent=2)

    return {"validation": validation, "ml_report": ml_report}


def _evaluate_task(df_feat: pd.DataFrame, target_col: str, task_name: str) -> Dict[str, Any]:
    sub = df_feat[df_feat[target_col].isin(CLASSES)].copy()
    tr = sub[sub["partition"] == "train"]
    va = sub[sub["partition"] == "val"]
    te = sub[sub["partition"] == "test"]

    feasibility = {
        "task": task_name,
        "total_labeled": int(len(sub)),
        "partition_counts": {"train": int(len(tr)), "val": int(len(va)), "test": int(len(te))},
        "class_counts": {str(k): int(v) for k, v in sub[target_col].value_counts().items()},
        "formats_represented": {str(k): int(v) for k, v in sub["format"].value_counts().items()},
        "independent_sources": int(sub["source_dataset"].nunique()),
    }

    if len(tr) < 100:
        feasibility["feasibility_decision"] = "FEATURE_ENGINEERING_AND_EXPLORATORY_BASELINE_ONLY"
        feasibility["reason"] = f"Only {len(tr)} training batch samples across {feasibility['independent_sources']} source datasets; insufficient for reliable ML generalization."
    else:
        feasibility["feasibility_decision"] = "CONTROLLED_EXPLORATORY_TRAINING_SINGLE_DOMAIN"
        feasibility["reason"] = f"{len(tr)} training samples available, but dominated by single receipt PDF domain ({feasibility['formats_represented']})."

    # Fit imputer strictly on train
    imputer = SimpleImputer(strategy="median")
    X_tr = imputer.fit_transform(tr[FEATURE_COLUMNS])
    X_va = imputer.transform(va[FEATURE_COLUMNS])
    X_te = imputer.transform(te[FEATURE_COLUMNS])
    y_tr, y_va, y_te = tr[target_col].values, va[target_col].values, te[target_col].values

    models = {
        "DummyMostFrequent": DummyClassifier(strategy="most_frequent"),
        "DecisionTree_d3": DecisionTreeClassifier(max_depth=3, random_state=SEED),
        "RandomForest_100": RandomForestClassifier(n_estimators=100, max_depth=8, random_state=SEED, n_jobs=1),
    }

    experiments: Dict[str, Any] = {}
    for name, clf in models.items():
        clf.fit(X_tr, y_tr)
        res_m = {}
        for split_name, X_s, y_s in (("val", X_va, y_va), ("test", X_te, y_te)):
            preds = clf.predict(X_s)
            res_m[split_name] = {
                "balanced_accuracy": round(float(balanced_accuracy_score(y_s, preds)), 4),
                "macro_f1": round(float(f1_score(y_s, preds, average="macro", zero_division=0)), 4),
                "confusion_matrix": confusion_matrix(y_s, preds, labels=CLASSES).tolist(),
                "per_class": classification_report(y_s, preds, labels=CLASSES, output_dict=True, zero_division=0),
            }
        experiments[name] = res_m

    feasibility["exploratory_experiments"] = experiments
    return feasibility


if __name__ == "__main__":
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "EDQI New Dataset"))
    out = build_feature_dataset(root)
    print(json.dumps({
        "validation": out["validation"],
        "task_a_decision": out["ml_report"]["task_a_data_quality"]["feasibility_decision"],
        "task_a_rf_test_macro_f1": out["ml_report"]["task_a_data_quality"]["exploratory_experiments"]["RandomForest_100"]["test"]["macro_f1"],
        "task_b_decision": out["ml_report"]["task_b_extraction_quality"]["feasibility_decision"],
        "task_b_rf_test_macro_f1": out["ml_report"]["task_b_extraction_quality"]["exploratory_experiments"]["RandomForest_100"]["test"]["macro_f1"],
    }, indent=2))

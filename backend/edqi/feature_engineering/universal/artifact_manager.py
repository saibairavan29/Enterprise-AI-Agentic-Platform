"""Trusted local artifact manager for universal EDQI exploratory models (NOT production approved)."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import balanced_accuracy_score, confusion_matrix, f1_score
from sklearn.tree import DecisionTreeClassifier

from .schema import FEATURE_COLUMNS, SCHEMA_VERSION

SEED = 20261228
CLASSES = ["HIGH_QUALITY", "MEDIUM_QUALITY", "POOR_QUALITY"]
MODEL_STATUS = ["EXPLORATORY", "NOT_PRODUCTION_APPROVED"]

TRUSTED_ARTIFACT_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..", "ml_engine", "exploratory_artifacts")
)

ALLOWED_MODEL_KEYS = {
    "task_a_rf": "task_a_rf_v1.0.0",
    "task_b_rf": "task_b_rf_v1.0.0",
    "task_b_dt": "task_b_dt_v1.0.0",
}


class ExploratoryArtifactError(Exception):
    """Raised when an exploratory artifact is missing, corrupted, or schema-incompatible."""


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


class ExploratoryArtifactManager:
    """Lazy, integrity-checked, schema-validated loader/persister for exploratory models."""

    def __init__(self, artifact_dir: Optional[str] = None) -> None:
        self.artifact_dir = os.path.abspath(artifact_dir or TRUSTED_ARTIFACT_DIR)
        self._cache: Dict[str, Tuple[Dict[str, Any], Dict[str, Any]]] = {}

    def _resolve_paths(self, model_key: str) -> Tuple[str, str]:
        if model_key not in ALLOWED_MODEL_KEYS:
            raise ExploratoryArtifactError(f"Untrusted or unknown exploratory model key: {model_key}")
        stem = ALLOWED_MODEL_KEYS[model_key]
        joblib_path = os.path.abspath(os.path.join(self.artifact_dir, f"{stem}.joblib"))
        meta_path = os.path.abspath(os.path.join(self.artifact_dir, f"{stem}.meta.json"))
        if not joblib_path.startswith(self.artifact_dir + os.sep):
            raise ExploratoryArtifactError("Path traversal rejected")
        return joblib_path, meta_path

    def load_model(self, model_key: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        if model_key in self._cache:
            return self._cache[model_key]

        joblib_path, meta_path = self._resolve_paths(model_key)
        if not os.path.exists(joblib_path) or not os.path.exists(meta_path):
            raise ExploratoryArtifactError(f"Exploratory artifact missing for {model_key}")

        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
        except Exception as exc:
            raise ExploratoryArtifactError(f"Corrupted metadata for {model_key}: {exc}") from exc

        if meta.get("schema_version") != SCHEMA_VERSION:
            raise ExploratoryArtifactError(
                f"Schema mismatch for {model_key}: expected {SCHEMA_VERSION}, got {meta.get('schema_version')}"
            )
        if meta.get("feature_columns") != FEATURE_COLUMNS:
            raise ExploratoryArtifactError(f"Feature column ordering mismatch for {model_key}")

        expected_sha = meta.get("artifact_sha256")
        actual_sha = _sha256_file(joblib_path)
        if not expected_sha or actual_sha != expected_sha:
            raise ExploratoryArtifactError(f"Artifact integrity check failed for {model_key}")

        try:
            bundle = joblib.load(joblib_path)
        except Exception as exc:
            raise ExploratoryArtifactError(f"Failed to deserialize {model_key}: {exc}") from exc

        if not isinstance(bundle, dict) or "imputer" not in bundle or "classifier" not in bundle:
            raise ExploratoryArtifactError(f"Invalid bundle structure for {model_key}")

        self._cache[model_key] = (bundle, meta)
        return bundle, meta

    def clear_cache(self) -> None:
        self._cache.clear()


def train_and_persist_exploratory_models(features_csv_path: str, artifact_dir: Optional[str] = None) -> Dict[str, Any]:
    """Reproduce Prompt 2 exploratory models from universal_features_v1.csv and persist them."""
    out_dir = os.path.abspath(artifact_dir or TRUSTED_ARTIFACT_DIR)
    os.makedirs(out_dir, exist_ok=True)
    df_feat = pd.read_csv(features_csv_path)

    specs = [
        ("task_a_rf", "data_quality_label", "Task A: Data Quality", "RandomForestClassifier", {"n_estimators": 100, "max_depth": 8, "random_state": SEED, "n_jobs": 1}, "Only 42 training batch samples across 8 sources; exploratory only, not generalizable."),
        ("task_b_rf", "extraction_quality_label", "Task B: Extraction Quality", "RandomForestClassifier", {"n_estimators": 100, "max_depth": 8, "random_state": SEED, "n_jobs": 1}, "Single-domain receipt PDFs + system log TXTs using synthetic truncation; not real OCR CER."),
        ("task_b_dt", "extraction_quality_label", "Task B: Extraction Quality", "DecisionTreeClassifier", {"max_depth": 3, "random_state": SEED}, "Single-domain receipt PDFs + system log TXTs using synthetic truncation; not real OCR CER."),
    ]

    persisted_summary: Dict[str, Any] = {}
    for model_key, target_col, task_label, cls_name, params, limitation in specs:
        sub = df_feat[df_feat[target_col].isin(CLASSES)].copy()
        tr = sub[sub["partition"] == "train"]
        va = sub[sub["partition"] == "val"]
        te = sub[sub["partition"] == "test"]

        imputer = SimpleImputer(strategy="median")
        X_tr = imputer.fit_transform(tr[FEATURE_COLUMNS])
        X_va = imputer.transform(va[FEATURE_COLUMNS])
        X_te = imputer.transform(te[FEATURE_COLUMNS])
        y_tr, y_va, y_te = tr[target_col].values, va[target_col].values, te[target_col].values

        # Track exact kept features after SimpleImputer drops all-NaN columns on train
        kept_mask = ~np.isnan(imputer.statistics_)
        kept_features = [c for c, keep in zip(FEATURE_COLUMNS, kept_mask) if keep]

        clf = RandomForestClassifier(**params) if cls_name == "RandomForestClassifier" else DecisionTreeClassifier(**params)
        clf.fit(X_tr, y_tr)

        metrics = {}
        for split_name, Xs, ys in (("val", X_va, y_va), ("test", X_te, y_te)):
            preds = clf.predict(Xs)
            metrics[split_name] = {
                "balanced_accuracy": round(float(balanced_accuracy_score(ys, preds)), 4),
                "macro_f1": round(float(f1_score(ys, preds, average="macro", zero_division=0)), 4),
                "confusion_matrix": confusion_matrix(ys, preds, labels=CLASSES).tolist(),
            }

        stem = ALLOWED_MODEL_KEYS[model_key]
        joblib_path = os.path.join(out_dir, f"{stem}.joblib")
        meta_path = os.path.join(out_dir, f"{stem}.meta.json")

        bundle = {"imputer": imputer, "classifier": clf, "kept_features": kept_features}
        joblib.dump(bundle, joblib_path, compress=3)
        sha256 = _sha256_file(joblib_path)

        meta = {
            "model_key": model_key,
            "model_version": stem,
            "task": task_label,
            "target_column": target_col,
            "status": MODEL_STATUS,
            "schema_version": SCHEMA_VERSION,
            "feature_columns": FEATURE_COLUMNS,
            "imputer_kept_features": kept_features,
            "classes": list(clf.classes_),
            "training_config": {"algorithm": cls_name, "params": params, "seed": SEED, "train_rows": int(len(tr))},
            "dataset_version": "universal_features_v1.csv",
            "evaluation_metrics": metrics,
            "library_versions": {"scikit_learn": sklearn.__version__, "joblib": joblib.__version__, "numpy": np.__version__, "pandas": pd.__version__},
            "created_at": datetime.now(timezone.utc).isoformat(),
            "artifact_sha256": sha256,
            "limitations": limitation,
        }
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2)

        persisted_summary[model_key] = {
            "model_version": stem,
            "sha256": sha256,
            "kept_features_count": len(kept_features),
            "test_macro_f1": metrics["test"]["macro_f1"],
        }

    return persisted_summary


if __name__ == "__main__":
    feat_csv = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "..", "EDQI New Dataset", "Prepared", "Features", "universal_features_v1.csv")
    )
    res = train_and_persist_exploratory_models(feat_csv)
    print(json.dumps(res, indent=2))

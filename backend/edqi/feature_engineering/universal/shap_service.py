"""Genuine SHAP TreeExplainer service for universal EDQI exploratory models."""

from __future__ import annotations

import math
from typing import Any, Dict, List

import numpy as np


class UniversalShapExplainer:
    """Computes on-demand TreeExplainer SHAP explanations with reconstruction verification."""

    CAUSAL_DISCLAIMER = (
        "SHAP values measure associative feature contributions to the exploratory model's "
        "predicted class probability, not causal data-quality proof."
    )

    def explain(
        self,
        classifier: Any,
        X_preprocessed: np.ndarray,
        kept_features: List[str],
        raw_features: Dict[str, float],
        predicted_class: str,
        class_probabilities: Dict[str, float],
        model_version: str,
        schema_version: str,
    ) -> Dict[str, Any]:
        try:
            import shap
        except Exception as exc:
            return {
                "explanation_status": "UNAVAILABLE",
                "reason": f"SHAP library unavailable: {exc}",
                "explained_model": model_version,
                "schema_version": schema_version,
            }

        if not hasattr(classifier, "tree_") and not hasattr(classifier, "estimators_"):
            return {
                "explanation_status": "NOT_APPLICABLE",
                "reason": f"TreeExplainer is unsupported for {type(classifier).__name__}",
                "explained_model": model_version,
                "schema_version": schema_version,
            }

        try:
            classes = list(classifier.classes_)
            if predicted_class not in classes:
                return {
                    "explanation_status": "UNAVAILABLE",
                    "reason": f"Predicted class '{predicted_class}' not in classifier classes {classes}",
                    "explained_model": model_version,
                    "schema_version": schema_version,
                }
            pred_idx = classes.index(predicted_class)

            explainer = shap.TreeExplainer(classifier)
            shap_vals = explainer.shap_values(X_preprocessed)
            exp_val = explainer.expected_value

            # Handle multiclass SHAP output across SHAP versions:
            # Case 1: list of (n_samples, n_features)
            # Case 2: 3D ndarray (n_samples, n_features, n_classes)
            if isinstance(shap_vals, list):
                vec = np.asarray(shap_vals[pred_idx])[0]
                base_val = float(np.asarray(exp_val).ravel()[pred_idx])
            else:
                arr = np.asarray(shap_vals)
                if arr.ndim == 3:
                    vec = arr[0, :, pred_idx]
                    base_val = float(np.asarray(exp_val).ravel()[pred_idx])
                elif arr.ndim == 2:
                    vec = arr[0, :]
                    base_val = float(np.asarray(exp_val).ravel()[0])
                else:
                    raise ValueError(f"Unsupported SHAP array shape: {arr.shape}")

            if len(vec) != len(kept_features):
                raise ValueError(
                    f"SHAP dimension mismatch: {len(vec)} values vs {len(kept_features)} features"
                )

            pred_prob = float(class_probabilities.get(predicted_class, 0.0))
            reconstructed = float(base_val + np.sum(vec))
            recon_error = abs(reconstructed - pred_prob)
            recon_ok = bool(recon_error <= 1e-4)

            contributions: Dict[str, float] = {}
            feat_vals_used: Dict[str, Any] = {}
            ranked = []
            for fname, sval in zip(kept_features, vec):
                sval_f = round(float(sval), 6)
                contributions[fname] = sval_f
                raw_v = raw_features.get(fname)
                feat_vals_used[fname] = None if (raw_v is None or (isinstance(raw_v, float) and math.isnan(raw_v))) else round(float(raw_v), 6)
                ranked.append({"feature": fname, "shap_value": sval_f, "feature_value": feat_vals_used[fname]})

            top_pos = sorted([r for r in ranked if r["shap_value"] > 0], key=lambda x: -x["shap_value"])[:5]
            top_neg = sorted([r for r in ranked if r["shap_value"] < 0], key=lambda x: x["shap_value"])[:5]

            return {
                "explanation_status": "AVAILABLE",
                "explained_model": model_version,
                "schema_version": schema_version,
                "explained_class": predicted_class,
                "base_value": round(base_val, 6),
                "reconstructed_output": round(reconstructed, 6),
                "expected_probability": round(pred_prob, 6),
                "reconstruction_error": round(recon_error, 8),
                "reconstruction_verified": recon_ok,
                "feature_contributions": contributions,
                "feature_values": feat_vals_used,
                "top_positive_features": top_pos,
                "top_negative_features": top_neg,
                "causal_disclaimer": self.CAUSAL_DISCLAIMER,
            }
        except Exception as exc:
            return {
                "explanation_status": "UNAVAILABLE",
                "reason": f"SHAP computation failed: {exc}",
                "explained_model": model_version,
                "schema_version": schema_version,
            }

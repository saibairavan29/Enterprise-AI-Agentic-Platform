"""Isolated shadow/exploratory assessment service (never alters deterministic EDQI)."""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd

from .artifact_manager import ExploratoryArtifactError, ExploratoryArtifactManager
from .extractors import UniversalFeatureExtractor
from .schema import FEATURE_COLUMNS, SCHEMA_VERSION
from .shap_service import UniversalShapExplainer

logger = logging.getLogger(__name__)


class ShadowAssessmentService:
    """Runs exploratory Task A / Task B inference and optional on-demand SHAP in isolation."""

    MODEL_DISPLAY_NAMES = {
        "task_a_rf": ("Task A Random Forest", "RandomForestClassifier"),
        "task_b_rf": ("Task B Random Forest", "RandomForestClassifier"),
        "task_b_dt": ("Task B Decision Tree", "DecisionTreeClassifier"),
    }

    def __init__(self, artifact_manager: Optional[ExploratoryArtifactManager] = None) -> None:
        self.artifact_manager = artifact_manager or ExploratoryArtifactManager()
        self.extractor = UniversalFeatureExtractor()
        self.shap_explainer = UniversalShapExplainer()

    def assess(
        self,
        source: Any,
        source_file_name: str,
        explicit_format: Optional[str] = None,
        enabled: bool = False,
        include_shap: bool = False,
        assessment_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        aid = assessment_id or str(uuid.uuid4())
        now_iso = datetime.now(timezone.utc).isoformat()

        if not enabled:
            return {
                "metadata": {
                    "assessment_id": aid,
                    "source_file": source_file_name,
                    "feature_schema_version": SCHEMA_VERSION,
                    "shadow_status": "DISABLED",
                    "execution_timestamp": now_iso,
                },
                "data_quality_prediction": None,
                "extraction_quality_prediction": None,
                "model_executions": [],
                "shap_explanation": None,
                "shap_explanations": [],
            }

        try:
            fmt = self.extractor.detect_format(source, explicit_format)
        except Exception:
            safe_fmt = (explicit_format or os.path.splitext(source_file_name)[1].lstrip(".") or "UNKNOWN").upper()
            safe_msg = f"Format '{safe_fmt}' is not supported by exploratory models (supported: CSV, XLSX, JSON, TXT, PDF)."
            return {
                "metadata": {
                    "assessment_id": aid,
                    "source_file": source_file_name,
                    "input_format": safe_fmt,
                    "feature_schema_version": SCHEMA_VERSION,
                    "shadow_status": "NOT_APPLICABLE",
                    "reason": safe_msg,
                    "execution_timestamp": now_iso,
                },
                "data_quality_prediction": {"prediction_status": "NOT_APPLICABLE", "reason": safe_msg},
                "extraction_quality_prediction": {"prediction_status": "NOT_APPLICABLE", "reason": safe_msg},
                "model_executions": [],
                "shap_explanation": {"explanation_status": "NOT_APPLICABLE", "reason": safe_msg},
                "shap_explanations": [],
            }

        try:
            rec = self.extractor.extract(
                source,
                sample_id=f"shadow_{aid}",
                explicit_format=fmt,
                source_dataset="live_upload",
                original_file=source_file_name,
                source_group=aid,
                partition="shadow",
            )
        except Exception as exc:
            return {
                "metadata": {
                    "assessment_id": aid,
                    "sample_id": f"shadow_{aid}",
                    "source_file": source_file_name,
                    "input_format": fmt,
                    "feature_schema_version": SCHEMA_VERSION,
                    "shadow_status": "FAILED",
                    "reason": f"Feature extraction failed: {exc}",
                    "execution_timestamp": now_iso,
                },
                "data_quality_prediction": {"prediction_status": "FAILED", "reason": str(exc)},
                "extraction_quality_prediction": {"prediction_status": "FAILED", "reason": str(exc)},
                "model_executions": [],
                "shap_explanation": {"explanation_status": "UNAVAILABLE", "reason": "Feature extraction failed"},
                "shap_explanations": [],
            }

        X_df = pd.DataFrame([[rec.features[c] for c in FEATURE_COLUMNS]], columns=FEATURE_COLUMNS)

        dq_pred: Dict[str, Any]
        eq_pred: Dict[str, Any]
        model_executions: List[Dict[str, Any]] = []
        shap_explanations: List[Dict[str, Any]] = []
        shap_out: Dict[str, Any] = {
            "explanation_status": "NOT_REQUESTED" if not include_shap else "NOT_APPLICABLE",
            "reason": "SHAP is computed on demand only when explicitly requested." if not include_shap else "No applicable exploratory model.",
        }

        shadow_status = "COMPLETED"
        model_version_used = "N/A"
        model_status_used = ["EXPLORATORY", "NOT_PRODUCTION_APPROVED"]

        if fmt in ("CSV", "XLSX", "JSON"):
            dq_pred, bundle_a, meta_a, st_a, exec_a = self._predict_task(
                "task_a_rf", X_df,
                warning="EXPLORATORY ONLY: Task A was trained on 42 batch samples across 8 sources and is NOT suitable for production enterprise data-quality decisions.",
            )
            model_executions.append(exec_a)
            if st_a != "COMPLETED":
                shadow_status = st_a
            else:
                model_version_used = meta_a["model_version"]
                if include_shap and bundle_a is not None:
                    X_imp = None
                    try:
                        X_imp = bundle_a["imputer"].transform(X_df)
                        shap_out = self.shap_explainer.explain(
                            bundle_a["classifier"],
                            X_imp,
                            bundle_a["kept_features"],
                            rec.features,
                            dq_pred["predicted_class"],
                            dq_pred["class_probabilities"],
                            meta_a["model_version"],
                            SCHEMA_VERSION,
                        )
                        shap_out["model_name"] = self.MODEL_DISPLAY_NAMES["task_a_rf"][0]
                        shap_explanations.append(shap_out)
                    except Exception:
                        logger.exception("Exploratory Task A SHAP explanation failed for %s", source_file_name)
                        shap_out = {
                            "explanation_status": "FAILED",
                            "model_name": self.MODEL_DISPLAY_NAMES["task_a_rf"][0],
                            "reason": "SHAP explanation failed",
                            "execution_stage": "shap_explanation",
                        }
                    finally:
                        if X_imp is not None:
                            del X_imp
            eq_pred = {
                "prediction_status": "NOT_APPLICABLE",
                "predicted_class": None,
                "class_probabilities": None,
                "reason": f"Extraction-quality Task B models apply to PDF/TXT, not {fmt}.",
            }
        else:
            # PDF / TXT -> Execute BOTH Task B Random Forest AND Task B Decision Tree independently
            dq_pred = {
                "prediction_status": "NOT_APPLICABLE",
                "predicted_class": None,
                "class_probabilities": None,
                "reason": f"Data-quality Task A model applies to CSV/XLSX/JSON, not {fmt}.",
            }
            eq_pred_rf, bundle_rf, meta_rf, st_rf, exec_rf = self._predict_task(
                "task_b_rf", X_df,
                warning="EXPLORATORY ONLY: Task B was trained on single-domain receipt PDFs and system log TXTs with synthetic truncation, not real OCR CER.",
            )
            eq_pred_dt, bundle_dt, meta_dt, st_dt, exec_dt = self._predict_task(
                "task_b_dt", X_df,
                warning="EXPLORATORY ONLY: Task B Decision Tree was trained on single-domain receipt PDFs and system log TXTs with synthetic truncation.",
            )
            model_executions.extend([exec_rf, exec_dt])

            rf_ok = (st_rf == "COMPLETED")
            dt_ok = (st_dt == "COMPLETED")
            if rf_ok and dt_ok:
                shadow_status = "COMPLETED"
                eq_pred = eq_pred_rf
                model_version_used = f"{meta_rf['model_version']}, {meta_dt['model_version']}" if meta_dt else meta_rf["model_version"]
            elif rf_ok or dt_ok:
                shadow_status = "PARTIALLY_COMPLETED"
                eq_pred = eq_pred_rf if rf_ok else eq_pred_dt
                model_version_used = meta_rf["model_version"] if rf_ok else meta_dt["model_version"]
            else:
                shadow_status = "FAILED"
                eq_pred = eq_pred_rf

            if include_shap:
                for m_key, p_res, bdl, mta in (
                    ("task_b_rf", eq_pred_rf, bundle_rf, meta_rf),
                    ("task_b_dt", eq_pred_dt, bundle_dt, meta_dt),
                ):
                    if bdl is not None and mta is not None and p_res.get("prediction_status") == "COMPLETED":
                        X_imp = None
                        try:
                            X_imp = bdl["imputer"].transform(X_df)
                            sh = self.shap_explainer.explain(
                                bdl["classifier"],
                                X_imp,
                                bdl["kept_features"],
                                rec.features,
                                p_res["predicted_class"],
                                p_res["class_probabilities"],
                                mta["model_version"],
                                SCHEMA_VERSION,
                            )
                            sh["model_name"] = self.MODEL_DISPLAY_NAMES[m_key][0]
                            shap_explanations.append(sh)
                        except Exception:
                            logger.exception("Exploratory Task B SHAP explanation failed for %s (%s)", m_key, source_file_name)
                        finally:
                            if X_imp is not None:
                                del X_imp
                if shap_explanations:
                    shap_out = shap_explanations[0]
                elif rf_ok or dt_ok:
                    shap_out = {
                        "explanation_status": "FAILED",
                        "reason": "SHAP explanation failed for applicable Task B models",
                        "execution_stage": "shap_explanation",
                    }

        del X_df
        return {
            "metadata": {
                "assessment_id": aid,
                "sample_id": rec.sample_id,
                "source_file": source_file_name,
                "input_format": fmt,
                "feature_schema_version": SCHEMA_VERSION,
                "model_version": model_version_used,
                "model_status": model_status_used,
                "shadow_status": shadow_status,
                "execution_timestamp": now_iso,
            },
            "data_quality_prediction": dq_pred,
            "extraction_quality_prediction": eq_pred,
            "model_executions": model_executions,
            "shap_explanation": shap_out,
            "shap_explanations": shap_explanations,
        }

    def _predict_task(self, model_key: str, X_df: pd.DataFrame, warning: str):
        disp_name, model_type = self.MODEL_DISPLAY_NAMES.get(model_key, (model_key, "Unknown"))
        try:
            bundle, meta = self.artifact_manager.load_model(model_key)
        except ExploratoryArtifactError as exc:
            logger.exception("Exploratory model %s artifact load failed", model_key)
            msg = str(exc)
            st = "FEATURE_SCHEMA_MISMATCH" if ("Schema" in msg or "Feature column" in msg) else "MODEL_ARTIFACT_UNAVAILABLE"
            legacy_st = "SCHEMA_INCOMPATIBLE" if st == "FEATURE_SCHEMA_MISMATCH" else "MODEL_UNAVAILABLE"
            exec_entry = {
                "model_key": model_key,
                "model_name": disp_name,
                "model_version": "N/A",
                "model_type": model_type,
                "execution_status": st,
                "predicted_class": None,
                "class_probabilities": None,
                "confidence": None,
                "applicability_status": "EXPLORATORY — NOT PRODUCTION APPROVED",
                "failure_reason": "Exploratory model artifact unavailable or schema incompatible",
                "execution_stage": "artifact_load",
            }
            return (
                {"prediction_status": legacy_st, "predicted_class": None, "class_probabilities": None, "reason": exec_entry["failure_reason"]},
                None, None, legacy_st, exec_entry,
            )

        try:
            X_imp = bundle["imputer"].transform(X_df)
            clf = bundle["classifier"]
            pred_cls = str(clf.predict(X_imp)[0])
            probs_arr = clf.predict_proba(X_imp)[0]
            probs = {str(c): round(float(p), 6) for c, p in zip(clf.classes_, probs_arr)}
            conf = probs.get(pred_cls)
            del X_imp
            exec_entry = {
                "model_key": model_key,
                "model_name": disp_name,
                "model_version": meta["model_version"],
                "model_type": model_type,
                "execution_status": "COMPLETED",
                "predicted_class": pred_cls,
                "class_probabilities": probs,
                "confidence": conf,
                "applicability_status": "EXPLORATORY — NOT PRODUCTION APPROVED",
                "failure_reason": None,
            }
            return (
                {
                    "prediction_status": "COMPLETED",
                    "predicted_class": pred_cls,
                    "class_probabilities": probs,
                    "model_evaluation_status": meta.get("status", ["EXPLORATORY", "NOT_PRODUCTION_APPROVED"]),
                    "warning": warning,
                },
                bundle, meta, "COMPLETED", exec_entry,
            )
        except Exception as exc:
            logger.exception("Exploratory model %s inference failed", model_key)
            exec_entry = {
                "model_key": model_key,
                "model_name": disp_name,
                "model_version": meta.get("model_version", "N/A"),
                "model_type": model_type,
                "execution_status": "MODEL_EXECUTION_FAILED",
                "predicted_class": None,
                "class_probabilities": None,
                "confidence": None,
                "applicability_status": "EXPLORATORY — NOT PRODUCTION APPROVED",
                "failure_reason": f"Inference failed: {exc}",
                "execution_stage": "inference",
            }
            return (
                {"prediction_status": "FAILED", "predicted_class": None, "class_probabilities": None, "reason": exec_entry["failure_reason"]},
                None, None, "FAILED", exec_entry,
            )

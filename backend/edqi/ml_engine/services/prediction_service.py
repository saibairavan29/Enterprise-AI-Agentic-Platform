import os
import time
import pandas as pd
import numpy as np
from datetime import datetime
from django.utils import timezone
from edqi.ml_engine.exceptions import PredictionException
from edqi.ml_engine.logging.ml_logger import MLLogger
from edqi.ml_engine.models import PredictionHistory, TrainedModel
from edqi.ml_engine.validators.feature_schema_validator import FeatureSchemaValidator, EXPECTED_FEATURES
from edqi.ml_engine.repositories.model_repository import ModelRepository
from edqi.ml_engine.repositories.prediction_repository import PredictionRepository
from edqi.ml_engine.repositories.training_repository import TrainingRepository
from edqi.ml_engine.feature_pipeline import FeaturePipeline
from edqi.ml_engine.anomaly_detector import AnomalyDetector
from edqi.ml_engine.training_engine import REV_CLASS_MAP, CLASS_MAP
from repository.models import KnowledgeRecord

class PredictionService:
    """
    Exposes interfaces for quality grade classification and anomaly detection inference, 
    verifying model compatibility and executing rule fallbacks on validation failures.
    """
    def __init__(self):
        self.training_repo = TrainingRepository()
        self.prediction_repo = PredictionRepository()

    def _get_confidence_level(self, prob: float) -> str:
        """
        Maps numeric probability to discrete confidence level tiers.
        """
        if prob >= 0.95:
            return 'VERY_HIGH'
        elif prob >= 0.85:
            return 'HIGH'
        elif prob >= 0.70:
            return 'MEDIUM'
        else:
            return 'LOW'

    def _execute_rule_fallback(self, record_id: int, clean_features: dict, reason: str) -> dict:
        """
        Executes fallback rule-based predictions when ML models are missing or incompatible.
        """
        start_time = time.time()
        MLLogger.warning(f"Executing rule-based fallback prediction (Reason: {reason})")

        quality_score = float(clean_features.get("quality_score", 100.0))
        
        # Map quality score back to the 4 categories
        if quality_score >= 90.0:
            grade = 'Excellent'
        elif quality_score >= 80.0:
            grade = 'Good'
        elif quality_score >= 60.0:
            grade = 'Average'
        else:
            grade = 'Poor'

        prob_dist = {
            'Excellent': 1.0 if grade == 'Excellent' else 0.0,
            'Good': 1.0 if grade == 'Good' else 0.0,
            'Average': 1.0 if grade == 'Average' else 0.0,
            'Poor': 1.0 if grade == 'Poor' else 0.0
        }

        duration_ms = (time.time() - start_time) * 1000.0

        # Record Prediction Metrics (Fallback)
        from edqi.metrics.metrics_service import MetricsService
        try:
            MetricsService.record_metric("prediction", "prediction_time_ms", duration_ms)
            MetricsService.record_metric("prediction", "confidence_score", 1.0)
            MetricsService.record_metric("prediction", "is_anomaly", 0.0)
        except Exception:
            pass

        rec_obj = KnowledgeRecord.objects.filter(pk=int(record_id)).first() if str(record_id).isdigit() else None

        import hashlib
        import json
        features_json = json.dumps(clean_features, sort_keys=True)
        feature_hash = hashlib.sha256(features_json.encode('utf-8')).hexdigest()

        prediction_record = PredictionHistory(
            knowledge_record=rec_obj,
            predicted_grade=grade,
            predicted_probability=prob_dist,
            is_anomaly=False,
            anomaly_score=0.0,
            model_name="RULE_FALLBACK",
            algorithm="Rule Engine",
            model_version="1.0.0",
            dataset_version="v1.0.0",
            feature_version="1.0",
            input_feature_hash=feature_hash,
            feature_schema_version="1.0",
            pipeline_version="1.0",
            prediction_source="Rule Engine",
            prediction_time_ms=round(duration_ms, 2),
            confidence_level="VERY_HIGH",
            execution_trace={
                "fallback_reason": reason,
                "input_features": clean_features
            }
        )
        self.prediction_repo.save_prediction(prediction_record)

        return {
            "prediction_id": str(prediction_record.prediction_id),
            "predicted_grade": grade,
            "predicted_probability": prob_dist,
            "is_anomaly": None,
            "anomaly_score": None,
            "anomaly_status": "NOT_APPLICABLE_FALLBACK_USED",
            "confidence_score": 1.0,
            "confidence_level": "VERY_HIGH",
            "model_version": "RULE_FALLBACK",
            "prediction_source": "Rule Engine",
            "fallback_used": True,
            "fallback_reason": reason,
            "prediction_time_ms": round(duration_ms, 2)
        }

    def predict_record_quality(self, record_id: int, ml_ready_features: dict) -> dict:
        """
        Orchestrates prediction flow: compatibility check, schema validation, 
        preprocessing, supervised grade predictions, unsupervised anomaly checks, 
        and persistence.
        """
        start_time = time.time()
        
        # Extract features and filter out metadata keys
        clean_features = {k: v for k, v in ml_ready_features.items() if k != "feature_names"}

        # 1. Retrieve active models & applicability matrix
        active_model = self.training_repo.get_active_classifier()
        active_anomaly = self.training_repo.get_active_anomaly_detector()

        models_applicability = self.training_repo.get_models_applicability(file_category='tabular')

        if not active_model:
            res = self._execute_rule_fallback(
                record_id, clean_features,
                "No ACTIVE classification model registered."
            )
            res["models_applicability"] = models_applicability
            return res

        # 2. Compatibility Checks
        if active_model.feature_count != len(clean_features):
            res = self._execute_rule_fallback(
                record_id, clean_features, 
                f"Feature count mismatch: model expects {active_model.feature_count}, got {len(clean_features)}."
            )
            res["models_applicability"] = models_applicability
            return res

        # 3. Schema Validation
        try:
            FeatureSchemaValidator.validate_features_dict(clean_features)
        except Exception as e:
            res = self._execute_rule_fallback(
                record_id, clean_features, 
                f"Features schema validation failed: {str(e)}"
            )
            res["models_applicability"] = models_applicability
            return res

        try:
            # 4. Load Preprocessing Pipeline and verify feature compatibility
            pipeline = FeaturePipeline.load_pipeline(active_model.pipeline_path)
            pipe_features = getattr(getattr(pipeline, "pipeline", None), "feature_names_in_", None)
            if pipe_features is not None and list(pipe_features) != list(EXPECTED_FEATURES):
                res = self._execute_rule_fallback(
                    record_id, clean_features,
                    f"Pipeline feature schema mismatch: pipeline expects {list(pipe_features)}, validator expects {list(EXPECTED_FEATURES)}."
                )
                res["models_applicability"] = models_applicability
                return res

            # Format inputs to DataFrame matching column orders
            input_df = pd.DataFrame([clean_features])[EXPECTED_FEATURES]
            scaled_features = pipeline.transform(input_df)

            # 5. Supervised quality classification & registry metadata validation
            classifier = ModelRepository.load_estimator(active_model.model_path)

            classes = (active_model.training_configuration or {}).get("classes")
            if not classes or not isinstance(classes, list):
                res = self._execute_rule_fallback(
                    record_id, clean_features,
                    f"Model registry metadata mismatch: '{active_model.model_name}' missing training_configuration['classes']."
                )
                res["models_applicability"] = models_applicability
                return res

            pred_encoded = int(classifier.predict(scaled_features)[0])
            prob_dist = classifier.predict_proba(scaled_features)[0]

            if len(classes) != len(prob_dist) or pred_encoded < 0 or pred_encoded >= len(classes):
                res = self._execute_rule_fallback(
                    record_id, clean_features,
                    f"Model registry metadata mismatch: classifier outputs {len(prob_dist)} classes, registry defines {len(classes)}."
                )
                res["models_applicability"] = models_applicability
                return res

            predicted_grade = classes[pred_encoded]
            confidence_score = float(prob_dist[pred_encoded])
            confidence_level = self._get_confidence_level(confidence_score)

            # Build probability distribution dictionary
            prob_dist_dict = {}
            for idx, prob in enumerate(prob_dist):
                class_label = classes[idx]
                prob_dist_dict[class_label] = round(float(prob), 4)

            # 6. Independent Unsupervised anomaly detection (never fabricate False/0.0 when unavailable)
            is_anomaly = None
            anomaly_score = None
            anomaly_status = "NOT_AVAILABLE"
            if active_anomaly and active_anomaly.model_path and active_anomaly.pipeline_path:
                try:
                    anom_pipe = FeaturePipeline.load_pipeline(active_anomaly.pipeline_path)
                    anom_pipe_features = getattr(getattr(anom_pipe, "pipeline", None), "feature_names_in_", None)
                    if anom_pipe_features is not None and list(anom_pipe_features) != list(EXPECTED_FEATURES):
                        anomaly_status = "NOT_APPLICABLE_SCHEMA_MISMATCH"
                    else:
                        anom_scaled = anom_pipe.transform(input_df)
                        detector_model = ModelRepository.load_estimator(active_anomaly.model_path)
                        is_anomaly_val, anomaly_score_val = AnomalyDetector(detector_model).predict_anomaly(anom_scaled)
                        is_anomaly = bool(is_anomaly_val)
                        anomaly_score = float(anomaly_score_val)
                        anomaly_status = "AVAILABLE"
                except Exception as anom_err:
                    MLLogger.warning(f"Anomaly detector unavailable: {anom_err}")
                    anomaly_status = "EXECUTION_FAILED"

            duration_ms = (time.time() - start_time) * 1000.0

            # Record Prediction Metrics
            from edqi.metrics.metrics_service import MetricsService
            try:
                MetricsService.record_metric("prediction", "prediction_time_ms", duration_ms)
                MetricsService.record_metric("prediction", "confidence_score", confidence_score)
                MetricsService.record_metric("prediction", "is_anomaly", 1.0 if is_anomaly else 0.0)
            except Exception:
                pass

            # 7. Database Persistence
            rec_obj = KnowledgeRecord.objects.filter(pk=int(record_id)).first() if str(record_id).isdigit() else None
            
            import hashlib
            import json
            features_json = json.dumps(clean_features, sort_keys=True)
            feature_hash = hashlib.sha256(features_json.encode('utf-8')).hexdigest()

            prediction_record = PredictionHistory(
                knowledge_record=rec_obj,
                predicted_grade=predicted_grade,
                predicted_probability=prob_dist_dict,
                is_anomaly=bool(is_anomaly) if is_anomaly is not None else False,
                anomaly_score=float(anomaly_score) if anomaly_score is not None else 0.0,
                model_name=active_model.model_name,
                algorithm=active_model.algorithm,
                model_version=active_model.version,
                dataset_version=active_model.dataset_version,
                feature_version="1.0",
                input_feature_hash=feature_hash,
                feature_schema_version="1.0",
                pipeline_version="1.0",
                prediction_source=active_model.algorithm,
                prediction_time_ms=round(duration_ms, 2),
                confidence_level=confidence_level,
                execution_trace={
                    "model_score": active_model.accuracy,
                    "pipeline_path": active_model.pipeline_path,
                    "input_features": clean_features,
                    "anomaly_status": anomaly_status,
                }
            )
            self.prediction_repo.save_prediction(prediction_record)

            # Increment TrainedModel prediction count and update last prediction timestamp
            active_model.prediction_count += 1
            active_model.last_prediction_at = timezone.now()
            active_model.save()

            if anomaly_status == "AVAILABLE" and active_anomaly:
                active_anomaly.prediction_count += 1
                active_anomaly.last_prediction_at = timezone.now()
                active_anomaly.save()

            MLLogger.prediction(f"Record {record_id} successfully classified: {predicted_grade} ({confidence_level})")

            return {
                "prediction_id": str(prediction_record.prediction_id),
                "predicted_grade": predicted_grade,
                "predicted_probability": prob_dist_dict,
                "is_anomaly": is_anomaly,
                "anomaly_score": anomaly_score,
                "anomaly_status": anomaly_status,
                "confidence_score": round(confidence_score, 4),
                "confidence_level": confidence_level,
                "model_version": active_model.model_name,
                "prediction_source": active_model.algorithm,
                "fallback_used": False,
                "fallback_reason": None,
                "prediction_time_ms": round(duration_ms, 2)
            }

        except Exception as e:
            MLLogger.exception("ML prediction execution crashed", e)
            return self._execute_rule_fallback(
                record_id, clean_features, 
                f"ML prediction execution failure: {str(e)}"
            )

    def predict_tabular_anomaly(self, quality_features: dict) -> dict:
        """
        Executes the independent Isolation Forest anomaly detector using the 10 generic
        tabular quality features (applicable to any tabular dataset, not limited to AB_NYC).
        """
        active_anomaly = self.training_repo.get_active_anomaly_detector()
        if not active_anomaly or not active_anomaly.model_path or not active_anomaly.pipeline_path:
            return {"is_anomaly": None, "anomaly_score": None, "anomaly_status": "NOT_AVAILABLE", "model_version": None}
        if not os.path.exists(active_anomaly.model_path) or not os.path.exists(active_anomaly.pipeline_path):
            return {"is_anomaly": None, "anomaly_score": None, "anomaly_status": "ARTIFACT_MISSING", "model_version": active_anomaly.model_name}
        try:
            anom_pipe = FeaturePipeline.load_pipeline(active_anomaly.pipeline_path)
            raw_feats = getattr(getattr(anom_pipe, "pipeline", None), "feature_names_in_", None)
            pipe_feats = list(raw_feats) if raw_feats is not None else []
            if not pipe_feats or any(f not in quality_features for f in pipe_feats):
                return {"is_anomaly": None, "anomaly_score": None, "anomaly_status": "NOT_APPLICABLE_SCHEMA_MISMATCH", "model_version": active_anomaly.model_name}
            df_in = pd.DataFrame([[float(quality_features[f]) for f in pipe_feats]], columns=pipe_feats)
            scaled = anom_pipe.transform(df_in)
            detector_model = ModelRepository.load_estimator(active_anomaly.model_path)
            is_anom, anom_score = AnomalyDetector(detector_model).predict_anomaly(scaled)
            return {
                "is_anomaly": bool(is_anom),
                "anomaly_score": float(anom_score),
                "anomaly_status": "AVAILABLE",
                "model_version": active_anomaly.model_name,
            }
        except Exception as exc:
            MLLogger.warning(f"Independent Isolation Forest execution failed: {exc}")
            return {"is_anomaly": None, "anomaly_score": None, "anomaly_status": "EXECUTION_FAILED", "model_version": active_anomaly.model_name}

    def predict_ab_nyc_xgboost(self, ab_nyc_features: dict) -> dict:
        """Executes the active AB_NYC_2019 XGBoost classifier independently when domain-compatible."""
        from edqi.ml_engine.models import TrainedModel
        xgb_model = TrainedModel.objects.filter(status='ACTIVE', algorithm__icontains='xgb').first()
        if not xgb_model or not xgb_model.model_path or not xgb_model.pipeline_path:
            return {"status": "NOT_AVAILABLE", "predicted_grade": None, "confidence_score": None}
        if not os.path.exists(xgb_model.model_path) or not os.path.exists(xgb_model.pipeline_path):
            return {"status": "ARTIFACT_MISSING", "predicted_grade": None, "confidence_score": None}
        try:
            pipe = FeaturePipeline.load_pipeline(xgb_model.pipeline_path)
            df_in = pd.DataFrame([[float(ab_nyc_features[f]) for f in EXPECTED_FEATURES]], columns=EXPECTED_FEATURES)
            scaled = pipe.transform(df_in)
            clf = ModelRepository.load_estimator(xgb_model.model_path)
            classes = (xgb_model.training_configuration or {}).get("classes") or ["HIGH_QUALITY", "MEDIUM_QUALITY", "POOR_QUALITY"]
            probs = clf.predict_proba(scaled)[0]
            idx = int(np.argmax(probs))
            return {
                "status": "APPLIED",
                "model_version": xgb_model.model_name,
                "predicted_grade": classes[idx],
                "confidence_score": round(float(probs[idx]), 4),
            }
        except Exception as exc:
            MLLogger.warning(f"Independent XGBoost execution failed: {exc}")
            return {"status": "EXECUTION_FAILED", "predicted_grade": None, "confidence_score": None}

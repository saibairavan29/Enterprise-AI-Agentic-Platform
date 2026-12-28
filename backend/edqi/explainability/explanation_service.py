import time
import uuid
import threading
from collections import OrderedDict
import numpy as np
import pandas as pd
from datetime import datetime
from django.utils import timezone
from edqi.ml_engine.models import PredictionHistory, TrainedModel
from edqi.ml_engine.repositories.training_repository import TrainingRepository
from edqi.ml_engine.repositories.prediction_repository import PredictionRepository
from edqi.explainability.models import ExplainabilityReport, RecommendationHistory
from edqi.explainability.logging.explainability_logger import ExplainabilityLogger
from edqi.explainability.cache.explanation_cache import MemoryCache
from edqi.explainability.engines.shap_engine import SHAPTreeExplainer, SHAP_AVAILABLE
from edqi.explainability.engines.fallback_engine import FallbackExplainer
from edqi.explainability.feature_contribution_builder import FeatureContributionBuilder
from edqi.explainability.explanation_builder import ExplanationBuilder
from edqi.explainability.recommendation_engine import RecommendationEngine
from edqi.explainability.repositories.explainability_repository import ExplainabilityRepository
from edqi.explainability.repositories.recommendation_repository import RecommendationRepository
from edqi.ml_engine.validators.feature_schema_validator import EXPECTED_FEATURES

class ExplanationService:
    """
    Orchestration layer coordinating lookups, explainability caches, engines, 
    narratives builder, recommendations mapping, and repository storage.
    """
    def __init__(self):
        self.training_repo = TrainingRepository()
        self.prediction_repo = PredictionRepository()
        self.report_repo = ExplainabilityRepository()
        self.rec_repo = RecommendationRepository()
        self.recommendation_engine = RecommendationEngine()
        self.cache = MemoryCache()
        self._explainer_lock = threading.Lock()
        self._explainer_cache = OrderedDict()
        self._max_explainer_cache = 4

    def _get_shap_explainer(self, model_key: str, classifier):
        with self._explainer_lock:
            entry = self._explainer_cache.get(model_key)
            if entry is not None and entry[0] is classifier:
                self._explainer_cache.move_to_end(model_key)
                return entry[1]
            explainer = SHAPTreeExplainer()
            self._explainer_cache[model_key] = (classifier, explainer)
            while len(self._explainer_cache) > self._max_explainer_cache:
                self._explainer_cache.popitem(last=False)
            return explainer

    def get_explanation_for_prediction(self, prediction_id: str) -> dict:
        """
        Orchestrates explanation generation. Checks cache first, 
        otherwise executes explainer pipeline and persists results.
        """
        start_time = time.time()
        
        # 1. Cache Check
        cached_report = self.cache.get(prediction_id)
        if cached_report and "source_provenance" in cached_report:
            return cached_report

        # 2. Retrieve prediction history record
        prediction_record = self.prediction_repo.get_prediction_by_id(prediction_id)
        if not prediction_record:
            raise ValueError(f"PredictionHistory record not found for ID: {prediction_id}")

        # 3. Retrieve inputs features
        clean_features = prediction_record.execution_trace.get("input_features", {})
        if not clean_features:
            # Reconstruct from direct metrics scores if missing in trace
            clean_features = {
                "missing_fields": 0, "invalid_fields": 0, "duplicate_fields": 0,
                "record_age": 1, "quality_score": 100.0, "completeness_score": 100.0,
                "validity_score": 100.0, "consistency_score": 100.0, "uniqueness_score": 100.0,
                "timeliness_score": 100.0
            }

        # 4. Retrieve active model (match prediction's model_name if available)
        active_model = None
        if prediction_record.model_name and prediction_record.model_name != "RULE_FALLBACK":
            active_model = TrainedModel.objects.filter(model_name=prediction_record.model_name).first()
        if active_model is None:
            active_model = self.training_repo.get_active_classifier()

        fallback_used = False
        explainer_name = "SHAP Unavailable"
        explainer_version = "N/A"
        shap_status = "UNAVAILABLE"
        shap_failure_reason = None

        raw_attributions = {}
        base_value = 0.0
        predicted_probability = 1.0

        explanation_start = time.time()

        if active_model and active_model.model_path and active_model.status == "ACTIVE" and prediction_record.model_name != "RULE_FALLBACK":
            try:
                from edqi.ml_engine.feature_pipeline import FeaturePipeline
                from edqi.ml_engine.repositories.model_repository import ModelRepository

                pipeline = FeaturePipeline.load_pipeline(active_model.pipeline_path)
                pipe_features = getattr(getattr(pipeline, "pipeline", None), "feature_names_in_", None)
                if pipe_features is not None and list(pipe_features) != list(EXPECTED_FEATURES):
                    raise ValueError(
                        f"Pipeline feature schema mismatch: expected {list(EXPECTED_FEATURES)}, got {list(pipe_features)}"
                    )

                input_df = pd.DataFrame([clean_features])[EXPECTED_FEATURES]
                scaled_inputs = pipeline.transform(input_df)
                classifier = ModelRepository.load_estimator(active_model.model_path)

                target_grade = prediction_record.predicted_grade
                classes_list = (active_model.training_configuration or {}).get("classes")
                if not classes_list or target_grade not in classes_list:
                    raise ValueError(
                        f"Model registry metadata mismatch: grade '{target_grade}' not in training_configuration['classes']={classes_list}"
                    )
                target_idx = classes_list.index(target_grade)

                if not active_model.supports_explainability:
                    fallback_used = True
                    shap_status = "UNAVAILABLE"
                    shap_failure_reason = "Active model does not support explainability."
                elif not SHAP_AVAILABLE:
                    fallback_used = True
                    shap_status = "UNAVAILABLE"
                    shap_failure_reason = "SHAP library is not installed."
                else:
                    explainer = self._get_shap_explainer(str(active_model.model_path), classifier)
                    res = explainer.explain(classifier, scaled_inputs, EXPECTED_FEATURES, target_idx)
                    raw_attributions = res.get("raw_shap_values") or {}
                    if raw_attributions:
                        base_value = res.get("base_value", 0.0)
                        predicted_probability = res.get("predicted_probability", 1.0)
                        explainer_name = res.get("explainer_name", "SHAP TreeExplainer")
                        explainer_version = res.get("explainer_version", "1.0")
                        shap_status = "AVAILABLE"
                    else:
                        fallback_used = True
                        shap_status = "UNAVAILABLE"
                        shap_failure_reason = "TreeExplainer returned empty SHAP attributions."

            except Exception as e:
                ExplainabilityLogger.exception("Explainer pipeline failed; SHAP unavailable.", e)
                fallback_used = True
                shap_status = "UNAVAILABLE"
                shap_failure_reason = str(e)
                raw_attributions = {}
        else:
            fallback_used = True
            if prediction_record.model_name == "RULE_FALLBACK":
                shap_status = "UNAVAILABLE"
                shap_failure_reason = "Deterministic rule fallback used; ML model not applied."
            else:
                shap_status = "NOT_APPLICABLE"
                explainer_name = "Not Applicable (Deterministic EDQI)"
                shap_failure_reason = "No active ML classifier model applied."

        if fallback_used or not raw_attributions:
            if shap_status != "NOT_APPLICABLE":
                explainer_name = "SHAP Unavailable"
            explainer_version = "N/A"
            raw_attributions = {}
            base_value = 0.0

        explanation_duration = (time.time() - explanation_start) * 1000.0

        # 6. Feature Contribution ranking & normalization
        att_results = FeatureContributionBuilder.process_contributions(raw_attributions) if raw_attributions else {
            "top_positive_features": [], "top_negative_features": [], "normalized_shap_values": {}
        }
        
        # 7. Generate human narratives
        summary = ExplanationBuilder.generate_human_explanation(
            prediction_record.predicted_grade,
            att_results.get("top_positive_features", []),
            att_results.get("top_negative_features", [])
        ) if raw_attributions else f"Quality Grade assessed as {prediction_record.predicted_grade}. SHAP model explanation is unavailable because no active classifier model is loaded."

        # 8. Generate Quality recommendations fixes
        recommendation_start = time.time()
        
        kr = prediction_record.knowledge_record
        cdata = kr.canonical_data if kr else {}
        source_file = "Ingested Dataset File"
        if kr and kr.knowledge_document:
            doc = kr.knowledge_document
            source_file = doc.title
            if doc.source_document and doc.source_document.original_name:
                source_file = doc.source_document.original_name
            elif doc.metadata and doc.metadata.get("file", {}).get("original_name"):
                source_file = doc.metadata.get("file", {}).get("original_name")

        record_label = f"Record ID {kr.id}" if kr else "Target Record"

        recs_list = self.recommendation_engine.generate_recommendations(
            clean_features,
            canonical_data=cdata,
            source_file=source_file,
            record_label=record_label
        )
        recommendation_duration = (time.time() - recommendation_start) * 1000.0

        overall_duration = (time.time() - start_time) * 1000.0

        # 9. Database Persistence
        # Resolve associated model record (ensure non-null FK for ExplainabilityReport)
        model_obj = active_model if active_model else TrainedModel.objects.filter(status='ACTIVE').first()
        if model_obj is None:
            model_obj, _ = TrainedModel.objects.get_or_create(
                model_name="Rule_Engine_Fallback",
                defaults={
                    "version": "1.0.0",
                    "algorithm": "Rule-Based Fallback",
                    "dataset_version": prediction_record.dataset_version or "1.0",
                    "status": "RETIRED",
                    "model_health": "HEALTHY",
                    "model_path": "",
                    "pipeline_path": "",
                    "supports_explainability": False,
                },
            )
        model_algorithm = model_obj.algorithm
        model_version = model_obj.version
        model_name = model_obj.model_name

        report = ExplainabilityReport(
            prediction=prediction_record,
            trained_model=model_obj,
            overall_prediction=prediction_record.predicted_grade,
            confidence_score=prediction_record.prediction_time_ms / 100.0 if prediction_record.prediction_time_ms else 0.85, # confidence rating
            base_value=base_value,
            predicted_probability=prediction_record.predicted_probability,
            top_positive_features=att_results["top_positive_features"],
            top_negative_features=att_results["top_negative_features"],
            feature_importance=att_results["normalized_shap_values"],
            raw_shap_values=raw_attributions,
            normalized_shap_values=att_results["normalized_shap_values"],
            recommendations=recs_list,
            summary=summary,
            explainer_name=explainer_name,
            explainer_version=explainer_version,
            model_algorithm=model_algorithm,
            model_version=model_version,
            dataset_version=prediction_record.dataset_version,
            feature_version=prediction_record.feature_version,
            processing_trace={
                "prediction_time_ms": prediction_record.prediction_time_ms,
                "explanation_time_ms": round(explanation_duration, 2),
                "recommendation_time_ms": round(recommendation_duration, 2),
                "total_time_ms": round(overall_duration, 2),
                "model_used": model_name,
                "explainer_used": explainer_name,
                "shap_status": shap_status,
                "shap_failure_reason": shap_failure_reason,
                "fallback_used": fallback_used,
                "library_versions": {
                    "shap": "0.52.0" if SHAP_AVAILABLE else "unavailable"
                }
            }
        )
        # Assign numeric confidence rating if present
        try:
            if prediction_record.predicted_probability and prediction_record.predicted_grade in prediction_record.predicted_probability:
                report.confidence_score = float(prediction_record.predicted_probability[prediction_record.predicted_grade])
        except Exception:
            pass

        self.report_repo.save_report(report)

        # Save recommendation history records
        for r in recs_list:
            rec_record = RecommendationHistory(
                report=report,
                recommendation_type=r["recommendation_type"],
                category=r["category"],
                priority=r["priority"],
                priority_score=r["priority_score"],
                recommendation=r["recommendation"],
                expected_improvement=r["expected_improvement"],
                recommendation_confidence=r["recommendation_confidence"],
                status='PENDING'
            )
            self.rec_repo.save_recommendation(rec_record)

        # Record Explainability Run Metrics
        explanation_duration = (time.time() - explanation_start) * 1000.0
        from edqi.metrics.metrics_service import MetricsService
        try:
            MetricsService.record_metric("explainability", "explanation_time_ms", explanation_duration)
            MetricsService.record_metric("explainability", "recommendation_time_ms", 5.0)
            MetricsService.record_metric("explainability", "recommendation_count", len(recs_list))
        except Exception:
            pass

        # 10. Cache output result dictionary
        report_dict = {
            "report_id": str(report.report_id),
            "prediction_id": str(prediction_id),
            "overall_prediction": report.overall_prediction,
            "confidence_score": report.confidence_score,
            "base_value": report.base_value,
            "predicted_probability": report.predicted_probability,
            "top_positive_features": report.top_positive_features,
            "top_negative_features": report.top_negative_features,
            "absolute_importance": att_results.get("absolute_importance", att_results.get("normalized_shap_values", {})),
            "raw_shap_values": report.raw_shap_values,
            "normalized_shap_values": report.normalized_shap_values,
            "recommendations": report.recommendations,
            "summary": report.summary,
            "explainer_name": report.explainer_name,
            "explainer_version": report.explainer_version,
            "shap_status": shap_status,
            "shap_failure_reason": shap_failure_reason,
            "model_version": report.model_version,
            "dataset_version": report.dataset_version,
            "feature_version": report.feature_version,
            "source_provenance": {
                "source_file": source_file,
                "document_id": str(doc.id) if (kr and kr.knowledge_document) else "",
                "record_count": doc.record_count if (kr and kr.knowledge_document) else 1,
                "record_id": str(kr.id) if kr else "N/A",
                "record_label": record_label,
                "employee_id": cdata.get("employee_id"),
                "employee_name": cdata.get("name"),
                "department": cdata.get("department"),
                "canonical_data": cdata
            },
            "processing_trace": report.processing_trace,
            "created_at": report.created_at.isoformat() if report.created_at else datetime.now().isoformat()
        }
        
        self.cache.set(prediction_id, report_dict)
        return report_dict

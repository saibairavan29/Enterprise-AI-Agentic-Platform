import logging
import time
import threading
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from django.http import HttpResponse

logger = logging.getLogger(__name__)

from edqi.explainability.logging.explainability_logger import ExplainabilityLogger
from edqi.explainability.repositories.explainability_repository import ExplainabilityRepository
from edqi.explainability.repositories.recommendation_repository import RecommendationRepository
from edqi.explainability.builders.statistics_builder import ExplainabilityStatisticsBuilder
from edqi.explainability.report_builder import ExplainabilityReportBuilder
from edqi.explainability.models import ExplainabilityReport, RecommendationHistory

_service_lock = threading.Lock()
_service_instance = None
_eval_service_instance = None
report_repo = ExplainabilityRepository()
rec_repo = RecommendationRepository()


def _is_personal_document(doc) -> bool:
    if doc is None:
        return False
    if doc.folder and getattr(doc.folder, "repository_type", None) == "personal":
        return True
    if (doc.logical_path or "").lower().startswith("personal/"):
        return True
    if isinstance(doc.metadata, dict) and doc.metadata.get("repository_type") == "personal":
        return True
    return False


def _user_can_access_document(user, doc) -> bool:
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    if not _is_personal_document(doc):
        return True
    if doc.owner_id == user.id:
        return True
    if doc.folder and doc.folder.owner_id == user.id:
        return True
    return False


def _user_can_access_report(user, report) -> bool:
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    if getattr(user, "is_superuser", False):
        return True
    pred = getattr(report, "prediction", None)
    kr = getattr(pred, "knowledge_record", None) if pred else None
    doc = getattr(kr, "knowledge_document", None) if kr else None
    if doc is not None:
        return _user_can_access_document(user, doc)
    meta = report.metadata if isinstance(report.metadata, dict) else {}
    doc_id = meta.get("document_id")
    if doc_id:
        from repository.models import KnowledgeDocument
        linked_doc = KnowledgeDocument.objects.select_related("folder").filter(id=doc_id).first()
        if linked_doc is not None:
            return _user_can_access_document(user, linked_doc)
    owner_id = meta.get("owner_id")
    if owner_id is not None:
        return owner_id == user.id
    return True


def _get_service():
    global _service_instance
    if _service_instance is None:
        with _service_lock:
            if _service_instance is None:
                from edqi.explainability.explanation_service import ExplanationService
                _service_instance = ExplanationService()
    return _service_instance


def _get_eval_service():
    global _eval_service_instance
    if _eval_service_instance is None:
        with _service_lock:
            if _eval_service_instance is None:
                from edqi.ml_engine.services.evaluation_service import EvaluationService
                _eval_service_instance = EvaluationService()
    return _eval_service_instance

class GenerateExplanationView(APIView):
    """
    POST /api/v1/edqi/explain/
    Generates explanation SHAP report and recommendations fix list for a prediction record.
    """
    def post(self, request):
        start = time.time()
        pred_id = request.data.get("prediction_id")
        if not pred_id:
            return Response({"error": "prediction_id is required"}, status=status.HTTP_400_BAD_REQUEST)
            
        try:
            report_dict = _get_service().get_explanation_for_prediction(pred_id)
            duration = (time.time() - start) * 1000.0
            ExplainabilityLogger.api_request("POST", "/api/v1/edqi/explain/", duration)
            return Response(report_dict, status=status.HTTP_200_OK)
        except Exception as e:
            ExplainabilityLogger.exception("Failed to generate explanation API run", e)
            return Response({"error": str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class ExplanationHistoryView(APIView):
    """
    GET /api/v1/edqi/explanations/
    Lists paginated explainability reports history logs using lightweight ORM projection.
    """
    def get(self, request):
        start = time.time()
        try:
            page = int(request.query_params.get("page", 1))
            if page < 1:
                return Response({"error": "page must be >= 1"}, status=status.HTTP_400_BAD_REQUEST)
        except (TypeError, ValueError):
            return Response({"error": "Invalid page parameter"}, status=status.HTTP_400_BAD_REQUEST)

        try:
            page_size = int(request.query_params.get("page_size", 25))
            if page_size < 1:
                return Response({"error": "page_size must be >= 1"}, status=status.HTTP_400_BAD_REQUEST)
            page_size = min(page_size, 100)
        except (TypeError, ValueError):
            return Response({"error": "Invalid page_size parameter"}, status=status.HTTP_400_BAD_REQUEST)

        paged = report_repo.list_reports(page=page, page_size=page_size, user=request.user)
        total_count = paged["count"]
        rows = paged["rows"]

        results = []
        for r in rows:
            orig_name = r.get("prediction__knowledge_record__knowledge_document__source_document__original_name")
            doc_title = r.get("prediction__knowledge_record__knowledge_document__title")
            source_file = orig_name or doc_title or "Dataset File"

            explainer_name = r.get("explainer_name") or "None (SHAP Unavailable)"

            created_at = r.get("created_at")
            results.append({
                "report_id": str(r["report_id"]),
                "prediction_id": str(r["prediction_id"]),
                "overall_prediction": r["overall_prediction"],
                "overall_score": r.get("overall_score"),
                "quality_grade": r.get("quality_grade"),
                "overall_ml_status": r.get("overall_ml_status"),
                "ml_classification_status": r.get("ml_classification_status"),
                "shap_status": r.get("shap_status"),
                "anomaly_status": r.get("anomaly_status"),
                "is_anomaly": r.get("is_anomaly"),
                "anomaly_score": r.get("anomaly_score"),
                "exploratory_shadow": r.get("exploratory_shadow"),
                "prediction_source": r.get("prediction_source"),
                "fallback_used": r.get("fallback_used"),
                "confidence_score": r["confidence_score"],
                "model_version": r["model_version"],
                "explainer_name": explainer_name,
                "source_file": source_file,
                "created_at": created_at.isoformat() if created_at else None,
            })

        has_next = (page * page_size) < total_count
        has_previous = page > 1
        duration = (time.time() - start) * 1000.0
        ExplainabilityLogger.api_request("GET", "/api/v1/edqi/explanations/", duration)
        return Response({
            "count": total_count,
            "next": has_next,
            "previous": has_previous,
            "page": page,
            "page_size": page_size,
            "results": results,
        }, status=status.HTTP_200_OK)


def _build_detail_payload(report):
    import os
    from edqi.models import EnterpriseDataQualityReport
    from edqi.calculators.quality_score import QualityScoreCalculator
    from edqi.calculators.quality_grade import QualityGradeCalculator
    from edqi.ml_engine.repositories.training_repository import TrainingRepository

    has_complete_persisted = (
        bool(report.overall_prediction)
        and report.raw_shap_values is not None
        and report.recommendations is not None
        and bool(report.summary)
    )
    if has_complete_persisted:
        svc = _get_service()
        cached = svc.cache.get(str(report.prediction_id))
        if cached and "source_provenance" in cached:
            report_dict = dict(cached)
        else:
            explainer_name = report.explainer_name or "None (SHAP Unavailable)"
            report_dict = {
                "report_id": str(report.report_id),
                "prediction_id": str(report.prediction_id),
                "overall_prediction": report.overall_prediction,
                "confidence_score": report.confidence_score,
                "base_value": report.base_value,
                "predicted_probability": report.predicted_probability,
                "top_positive_features": report.top_positive_features,
                "top_negative_features": report.top_negative_features,
                "raw_shap_values": report.raw_shap_values,
                "normalized_shap_values": report.normalized_shap_values,
                "recommendations": report.recommendations,
                "summary": report.summary,
                "explainer_name": explainer_name,
                "explainer_version": report.explainer_version,
                "model_version": report.model_version,
                "dataset_version": report.dataset_version,
                "feature_version": report.feature_version,
                "processing_trace": report.processing_trace,
                "created_at": report.created_at.isoformat() if report.created_at else None,
            }
    else:
        try:
            report_dict = _get_service().get_explanation_for_prediction(str(report.prediction_id))
        except Exception:
            report_dict = {
                "report_id": str(report.report_id),
                "prediction_id": str(report.prediction_id),
                "overall_prediction": report.overall_prediction,
                "confidence_score": report.confidence_score,
                "base_value": report.base_value,
                "predicted_probability": report.predicted_probability,
                "top_positive_features": report.top_positive_features,
                "top_negative_features": report.top_negative_features,
                "raw_shap_values": report.raw_shap_values,
                "normalized_shap_values": report.normalized_shap_values,
                "recommendations": report.recommendations,
                "summary": report.summary,
                "explainer_name": report.explainer_name or "None (SHAP Unavailable)",
                "explainer_version": report.explainer_version,
                "model_version": report.model_version,
                "dataset_version": report.dataset_version,
                "feature_version": report.feature_version,
                "processing_trace": report.processing_trace,
                "created_at": report.created_at.isoformat() if report.created_at else None,
            }

    trace_data = report.processing_trace if isinstance(report.processing_trace, dict) else {}
    meta_data = report.metadata if isinstance(report.metadata, dict) else {}

    # If this report was persisted by a live AssessDatasetQualityView run, restore exact run-level fields
    if meta_data.get("live_assessment") or trace_data.get("overall_score") is not None:
        if "source_provenance" in trace_data:
            report_dict["source_provenance"] = trace_data["source_provenance"]
        if "structural_stats" in trace_data:
            report_dict["structural_stats"] = trace_data["structural_stats"]
        if "models_applicability" in trace_data:
            report_dict["models_applicability"] = trace_data["models_applicability"]
        if "score_traceability" in trace_data:
            report_dict["score_traceability"] = trace_data["score_traceability"]
        if "input_features" in trace_data:
            report_dict["input_features"] = trace_data["input_features"]
        if trace_data.get("overall_score") is not None:
            report_dict["overall_score"] = float(trace_data["overall_score"])
            report_dict["quality_grade"] = trace_data.get("quality_grade") or QualityGradeCalculator.calculate_grade(
                float(trace_data["overall_score"]), {}
            )
        for k in ("ml_classification_status", "ml_classification_reason", "champion_model", "prediction_source", "fallback_used", "fallback_reason", "shap_status", "shap_failure_reason", "anomaly_status", "is_anomaly", "anomaly_score", "file_category", "diagnostic_status", "diagnostic_summary", "overall_ml_status", "exploratory_shadow"):
            if k in trace_data:
                report_dict[k] = trace_data[k]
        ml_st = report_dict.get("ml_classification_status")
        if ml_st == "NOT APPLICABLE":
            ml_st = "NOT_APPLICABLE"
            report_dict["ml_classification_status"] = ml_st
        if ml_st in {"NOT_APPLICABLE", "NOT_APPLICABLE_DOMAIN_MISMATCH"}:
            report_dict["overall_prediction"] = None
            report_dict["shap_status"] = "NOT_APPLICABLE"
        if not report_dict.get("explainer_name"):
            report_dict["explainer_name"] = report.explainer_name or "Not Applicable (Deterministic EDQI)"
        resolved_recs = list(trace_data.get("resolved_recommendations") or [])
        report_dict["resolved_recommendations"] = resolved_recs
        assessed_val = report_dict.get("overall_score")
        if assessed_val is not None and resolved_recs:
            recs_list = report_dict.get("recommendations") or []
            delta_sum = 0.0
            for r_idx in resolved_recs:
                if isinstance(r_idx, int) and 0 <= r_idx < len(recs_list):
                    item = recs_list[r_idx]
                    raw_imp = item.get("overall_score_impact", item.get("expected_improvement", 0.0))
                    try:
                        delta_sum += float(raw_imp or 0.0)
                    except (TypeError, ValueError):
                        pass
            report_dict["projected_score_after_fixes"] = round(min(100.0, float(assessed_val) + delta_sum), 2)
        else:
            report_dict["projected_score_after_fixes"] = None
        return report_dict

    prediction = report.prediction
    source_file = meta_data.get("source_file") or "Dataset File"
    doc_id = meta_data.get("document_id") or ""
    rec_count = 1
    logical_path = "/"

    if prediction and prediction.knowledge_record:
        kr = prediction.knowledge_record
        if kr.knowledge_document:
            doc = kr.knowledge_document
            source_file = doc.title
            doc_id = str(doc.id)
            rec_count = doc.record_count or 1
            logical_path = doc.logical_path or (doc.folder.logical_path if doc.folder else "/")
            if doc.source_document and doc.source_document.original_name:
                source_file = doc.source_document.original_name

    file_ext = os.path.splitext(source_file)[1].lower().strip('.')
    if file_ext in ['csv', 'xlsx', 'xls', 'tsv']:
        file_category = 'tabular'
    elif file_ext == 'json':
        file_category = 'json'
    elif file_ext in ['pdf']:
        file_category = 'pdf'
    elif file_ext in ['docx', 'doc', 'txt', 'md']:
        file_category = 'text_doc'
    elif file_ext in ['png', 'jpg', 'jpeg', 'tiff', 'bmp']:
        file_category = 'image'
    else:
        file_category = 'tabular' if (prediction and prediction.knowledge_record and prediction.knowledge_record.canonical_data) else 'text_doc'

    input_features = {}
    if trace_data.get("input_features"):
        input_features = trace_data.get("input_features", {})
    elif prediction and prediction.execution_trace:
        input_features = prediction.execution_trace.get("input_features", {})
    if not input_features:
        input_features = report_dict.get("input_features", {})
    if input_features:
        report_dict["input_features"] = input_features

    structural_stats = {"label": f"File: {source_file}", "records_count": rec_count}

    recs = report_dict.get("recommendations", [])
    sanitized_recs = []
    for r in recs:
        rec_text = str(r.get("recommendation", ""))
        field_name = str(r.get("field_name", ""))
        if file_category != 'tabular' and ("employee_id" in rec_text or "employee_id" in field_name or "joining_date" in field_name):
            sanitized_recs.append({
                "priority": "HIGH",
                "category": "Text Completeness" if file_category == 'text_doc' else "Extraction Integrity",
                "field_name": "Document Content",
                "current_value": "Incomplete Section",
                "source_file": source_file,
                "logical_path": logical_path,
                "record_label": f"Document '{source_file}'",
                "recommendation": f"Verify text completeness and required terms in document '{source_file}'.",
                "expected_improvement": 15.0,
                "recommendation_confidence": 95.0
            })
        else:
            r["source_file"] = r.get("source_file") or source_file
            r["logical_path"] = r.get("logical_path") or logical_path
            sanitized_recs.append(r)

    q_rep = None
    if prediction and prediction.knowledge_record:
        q_rep = EnterpriseDataQualityReport.objects.filter(
            knowledge_record=prediction.knowledge_record
        ).order_by('-created_at').first()
    if not q_rep and doc_id:
        q_rep = EnterpriseDataQualityReport.objects.filter(
            knowledge_record__knowledge_document_id=doc_id
        ).order_by('-created_at').first()

    seen_rec_keys = {
        (str(r.get("category", "")).lower(), str(r.get("field_name", "")).lower(), str(r.get("recommendation", "")).strip())
        for r in sanitized_recs
    }
    hr_legacy_fields = {"employee_id", "email", "department", "salary", "joining_date"}
    if not sanitized_recs and q_rep is not None:
        for iss in q_rep.issues.all()[:15]:
            itype = str(iss.issue_type or "").upper()
            fname_lower = str(iss.field_name or "").lower().strip()
            if file_category != "tabular" and itype == "MISSING_FIELD" and fname_lower in hr_legacy_fields:
                continue
            if "MISSING" in itype:
                dim_label = "Completeness"
            elif "DUPLICATE" in itype:
                dim_label = "Uniqueness"
            elif "INCONSISTENT" in itype:
                dim_label = "Consistency"
            elif "OUTDATED" in itype:
                dim_label = "Timeliness"
            else:
                dim_label = "Validity"
            rec_text = iss.suggested_fix or iss.description or f"Review field '{iss.field_name}'."
            dedup_key = (dim_label.lower(), fname_lower, rec_text.strip())
            if dedup_key in seen_rec_keys:
                continue
            seen_rec_keys.add(dedup_key)
            rec_entry = {
                "priority": iss.severity or "MEDIUM",
                "category": dim_label,
                "field_name": iss.field_name or "N/A",
                "current_value": iss.actual_value or "N/A",
                "expected_value": iss.expected_value or "N/A",
                "source_file": source_file,
                "logical_path": logical_path,
                "record_label": source_file if file_category != "tabular" else (f"Record ID {prediction.knowledge_record_id}" if prediction and prediction.knowledge_record_id else source_file),
                "recommendation": rec_text,
                "expected_improvement": 0.0,
                "overall_score_impact": 0.0,
                "quantifiable": False,
                "recommendation_confidence": round(float(iss.recommendation_confidence or 0.85) * 100.0, 1) if (iss.recommendation_confidence or 0) <= 1.0 else float(iss.recommendation_confidence),
                "full_explanation": iss.description,
            }
            if file_category == "tabular":
                rec_entry["affected_records_count"] = 1
            sanitized_recs.append(rec_entry)

    report_dict["recommendations"] = sanitized_recs
    report_dict["structural_stats"] = structural_stats

    models_applicability = TrainingRepository().get_models_applicability(file_category)
    report_dict["models_applicability"] = models_applicability

    rf_status = models_applicability.get("random_forest", {}).get("status")
    has_real_shap = bool(report_dict.get("raw_shap_values")) and report_dict.get("explainer_name") == "SHAP TreeExplainer"
    if file_category != 'tabular':
        report_dict["ml_classification_status"] = "NOT_APPLICABLE"
        report_dict["shap_status"] = "NOT_APPLICABLE"
        report_dict["overall_prediction"] = None
    elif has_real_shap:
        report_dict["ml_classification_status"] = "AVAILABLE"
        report_dict["shap_status"] = "AVAILABLE"
    elif rf_status == "ARTIFACT MISSING":
        report_dict["ml_classification_status"] = "ARTIFACT MISSING"
        report_dict["shap_status"] = "NOT_APPLICABLE"
        if not report_dict.get("overall_prediction") or (prediction and prediction.model_name in {"Deterministic_EDQI", "Not_Applicable", ""}):
            report_dict["overall_prediction"] = None
    elif trace_data.get("fallback_used") is True:
        report_dict["ml_classification_status"] = "FALLBACK"
        report_dict["shap_status"] = "UNAVAILABLE"
    else:
        report_dict["ml_classification_status"] = rf_status or "UNKNOWN_LEGACY"
        report_dict["shap_status"] = "UNAVAILABLE" if report_dict.get("explainer_name") == "None (SHAP Unavailable)" else "UNKNOWN_LEGACY"

    report_dict["source_provenance"] = {
        "source_file": source_file,
        "logical_path": logical_path,
        "document_id": doc_id or "N/A",
        "record_id": structural_stats.get("label", source_file),
        "record_label": f"{file_category.upper()}: {source_file}",
        "department": "Enterprise Data Quality Intelligence"
    }

    if q_rep and q_rep.overall_quality_score is not None:
        authoritative_score = float(q_rep.overall_quality_score)
        authoritative_grade = QualityGradeCalculator.calculate_grade(authoritative_score, {})
        q_trace = q_rep.processing_trace if isinstance(q_rep.processing_trace, dict) else {}
        if isinstance(q_trace.get("score_traceability"), dict) and abs(float(q_trace["score_traceability"].get("final_score", -1)) - authoritative_score) <= 0.05:
            report_dict["score_traceability"] = q_trace["score_traceability"]
        else:
            raw_dims = {
                "completeness": q_rep.completeness_score,
                "validity": q_rep.validity_score,
                "consistency": q_rep.consistency_score,
                "uniqueness": q_rep.uniqueness_score,
                "timeliness": q_rep.timeliness_score,
            }
            dim_scores = {k: float(v) for k, v in raw_dims.items() if isinstance(v, (int, float))}
            if dim_scores:
                trace = QualityScoreCalculator.calculate_score_with_traceability(dim_scores, file_category=file_category)
                trace_score = trace.get("final_score")
                if trace_score is not None and abs(float(trace_score) - authoritative_score) > 0.05:
                    discrepancy = {"persisted_score": authoritative_score, "traceability_score": float(trace_score)}
                    trace["score_discrepancy"] = discrepancy
                    report_dict["score_discrepancy"] = discrepancy
                report_dict["score_traceability"] = trace
        report_dict["overall_score"] = authoritative_score
        report_dict["quality_grade"] = authoritative_grade
    else:
        ab_nyc_keys = {"price_log", "minimum_nights_log", "latitude_raw", "longitude_raw"}
        has_ab_nyc_feats = isinstance(input_features, dict) and bool(ab_nyc_keys.intersection(input_features.keys()))
        edqi_dim_keys = {
            "completeness", "validity", "consistency", "uniqueness", "timeliness",
            "completeness_score", "validity_score", "consistency_score", "uniqueness_score", "timeliness_score",
            "readability", "text_completeness", "encoding_validity", "structure_consistency",
            "extraction_integrity", "page_coverage", "syntax_integrity", "ocr_confidence",
            "schema_validity", "key_uniqueness",
            "resolution_quality", "ocr_extractability", "noise_ratio", "aspect_ratio_validity",
        }
        edqi_inputs = (
            {k: float(v) for k, v in input_features.items() if k in edqi_dim_keys and isinstance(v, (int, float))}
            if (isinstance(input_features, dict) and not has_ab_nyc_feats)
            else {}
        )
        if edqi_inputs:
            trace = QualityScoreCalculator.calculate_score_with_traceability(edqi_inputs, file_category)
            report_dict["score_traceability"] = trace
            score_val = float(trace["final_score"])
            report_dict["overall_score"] = score_val
            report_dict["quality_grade"] = QualityGradeCalculator.calculate_grade(score_val, {})
        else:
            report_dict["overall_score"] = None
            report_dict["quality_grade"] = None

    if not report_dict.get("explainer_name"):
        report_dict["explainer_name"] = report.explainer_name or "None (SHAP Unavailable)"

    return report_dict


class ExplanationDetailView(APIView):
    """
    GET /api/v1/edqi/explanations/<id>/
    Fetches explanation report details, supporting optional query formatting (JSON/MD/CSV).
    Enforces repository authorization.
    """
    def get(self, request, pk):
        start = time.time()
        report = report_repo.get_report_by_id(pk)
        if not report:
            report = report_repo.get_report_by_prediction(pk)

        if not report or not _user_can_access_report(request.user, report):
            return Response({"error": "Explanation Report not found"}, status=status.HTTP_404_NOT_FOUND)

        report_dict = _build_detail_payload(report)

        export_format = request.query_params.get("format", "json").lower().strip()
        duration = (time.time() - start) * 1000.0
        ExplainabilityLogger.api_request("GET", f"/api/v1/edqi/explanations/{pk}/", duration)

        if export_format == "md":
            md_content = ExplainabilityReportBuilder.generate_markdown_report(report_dict)
            return HttpResponse(md_content, content_type="text/markdown; charset=utf-8")
        elif export_format == "csv":
            csv_content = ExplainabilityReportBuilder.generate_csv_report(report_dict)
            response = HttpResponse(csv_content, content_type="text/csv; charset=utf-8")
            response['Content-Disposition'] = f'attachment; filename="explainability_report_{pk}.csv"'
            return response
        else:
            return Response(report_dict, status=status.HTTP_200_OK)


class ExplanationExportView(APIView):
    """
    GET /api/v1/edqi/explanations/<uuid:pk>/export/<str:export_format>/
    Dedicated export endpoint bypassing DRF ?format= content negotiation.
    Supports json, md/markdown, and csv.
    """
    def get(self, request, pk, export_format):
        start = time.time()
        fmt = str(export_format or "").lower().strip()
        if fmt not in {"json", "md", "markdown", "csv"}:
            return Response(
                {"error": f"Unsupported export format '{export_format}'. Supported: json, md, csv."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        report = report_repo.get_report_by_id(pk)
        if not report:
            report = report_repo.get_report_by_prediction(pk)
        if not report or not _user_can_access_report(request.user, report):
            return Response({"error": "Explanation Report not found"}, status=status.HTTP_404_NOT_FOUND)

        report_dict = _build_detail_payload(report)
        duration = (time.time() - start) * 1000.0
        ExplainabilityLogger.api_request("GET", f"/api/v1/edqi/explanations/{pk}/export/{fmt}/", duration)

        if fmt == "json":
            json_content = ExplainabilityReportBuilder.generate_json_report(report_dict)
            response = HttpResponse(json_content, content_type="application/json; charset=utf-8")
            response["Content-Disposition"] = f'attachment; filename="edqi_report_{report.report_id}.json"'
            return response
        if fmt in {"md", "markdown"}:
            md_content = ExplainabilityReportBuilder.generate_markdown_report(report_dict)
            response = HttpResponse(md_content, content_type="text/markdown; charset=utf-8")
            response["Content-Disposition"] = f'attachment; filename="edqi_report_{report.report_id}.md"'
            return response
        csv_content = ExplainabilityReportBuilder.generate_csv_report(report_dict)
        response = HttpResponse(csv_content, content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = f'attachment; filename="edqi_report_{report.report_id}.csv"'
        return response


class ExplanationResolveRecommendationView(APIView):
    """
    POST /api/v1/edqi/explanations/<uuid:pk>/resolve-recommendation/
    Persists recommendation resolution tracking on ExplainabilityReport.processing_trace
    without modifying the authoritative assessed EDQI score or original dataset.
    """
    def post(self, request, pk):
        from django.db import transaction
        from django.utils import timezone

        start = time.time()
        report = report_repo.get_report_by_id(pk)
        if not report:
            report = report_repo.get_report_by_prediction(pk)
        if not report or not _user_can_access_report(request.user, report):
            return Response({"error": "Explanation Report not found"}, status=status.HTTP_404_NOT_FOUND)

        raw_idx = request.data.get("recommendation_index")
        if raw_idx is None:
            raw_idx = request.data.get("index")
        if isinstance(raw_idx, bool) or raw_idx is None:
            return Response({"error": "recommendation_index is required"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            rec_idx = int(raw_idx)
        except (TypeError, ValueError):
            return Response({"error": "recommendation_index must be an integer"}, status=status.HTTP_400_BAD_REQUEST)

        recs = report.recommendations if isinstance(report.recommendations, list) else []
        if rec_idx < 0 or rec_idx >= len(recs):
            return Response(
                {"error": f"recommendation_index {rec_idx} out of range (0..{max(0, len(recs) - 1)})"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            trace = dict(report.processing_trace or {})
            resolved_list = [int(i) for i in (trace.get("resolved_recommendations") or []) if isinstance(i, int)]
            already_resolved = rec_idx in resolved_list
            if not already_resolved:
                resolved_list.append(rec_idx)
                audit_list = list(trace.get("resolution_audit") or [])
                audit_list.append({
                    "recommendation_index": rec_idx,
                    "resolved_by": request.user.id if request.user and request.user.is_authenticated else None,
                    "resolved_at": timezone.now().isoformat(),
                })
                trace["resolution_audit"] = audit_list
            trace["resolved_recommendations"] = resolved_list
            report.processing_trace = trace
            report.save(update_fields=["processing_trace"])

            assessed_score = trace.get("overall_score")
            delta_sum = 0.0
            for r_i in resolved_list:
                if 0 <= r_i < len(recs):
                    item = recs[r_i]
                    raw_imp = item.get("overall_score_impact", item.get("expected_improvement", 0.0))
                    try:
                        delta_sum += float(raw_imp or 0.0)
                    except (TypeError, ValueError):
                        pass
            projected_score = (
                round(min(100.0, float(assessed_score) + delta_sum), 2)
                if assessed_score is not None
                else None
            )

            # Update matching RecommendationHistory only when a verifiable match exists
            rec_item = recs[rec_idx]
            rec_text = str(rec_item.get("recommendation") or "")
            rec_cat = str(rec_item.get("category") or rec_item.get("affected_dimension") or "")
            matching_hist = RecommendationHistory.objects.filter(
                report=report,
                recommendation=rec_text,
            )
            if rec_cat:
                matching_hist = matching_hist.filter(category=rec_cat)
            if matching_hist.count() == 1:
                hist_obj = matching_hist.first()
                hist_obj.status = "IMPLEMENTED"
                hist_obj.recommendation_accepted = True
                hist_obj.recommendation_applied = True
                hist_obj.execution_timestamp = timezone.now()
                if assessed_score is not None:
                    hist_obj.before_score = float(assessed_score)
                    hist_obj.after_score = float(projected_score)
                    hist_obj.actual_improvement = round(float(projected_score) - float(assessed_score), 4)
                hist_obj.save(update_fields=[
                    "status",
                    "recommendation_accepted",
                    "recommendation_applied",
                    "execution_timestamp",
                    "before_score",
                    "after_score",
                    "actual_improvement",
                ])

        # Invalidate detail cache so subsequent GET returns persisted resolution state
        try:
            svc = _get_service()
            if hasattr(svc, "cache") and hasattr(svc.cache, "cache"):
                svc.cache.cache.pop(str(report.prediction_id), None)
        except Exception:
            pass

        duration = (time.time() - start) * 1000.0
        ExplainabilityLogger.api_request("POST", f"/api/v1/edqi/explanations/{pk}/resolve-recommendation/", duration)
        return Response({
            "report_id": str(report.report_id),
            "recommendation_index": rec_idx,
            "resolved_recommendations": resolved_list,
            "assessed_score": float(assessed_score) if assessed_score is not None else None,
            "projected_score_after_fixes": projected_score,
            "already_resolved": already_resolved,
            "status": "IMPLEMENTED",
        }, status=status.HTTP_200_OK)


class RecommendationHistoryView(APIView):
    """
    GET /api/v1/edqi/recommendations/
    Lists all generated actions suggestions fixes.
    """
    def get(self, request):
        start = time.time()
        recs = rec_repo.list_recommendations()
        data = []
        for r in recs:
            if not getattr(r, "report", None) or not _user_can_access_report(request.user, r.report):
                continue
            data.append({
                "recommendation_id": str(r.recommendation_id),
                "report_id": str(r.report_id),
                "prediction_id": str(r.report.prediction_id) if r.report else "",
                "recommendation_type": r.recommendation_type,
                "category": r.category,
                "priority": r.priority,
                "priority_score": r.priority_score,
                "recommendation": r.recommendation,
                "expected_improvement": r.expected_improvement,
                "recommendation_confidence": r.recommendation_confidence,
                "status": r.status,
                "created_at": r.created_at.isoformat() if r.created_at else None
            })
        duration = (time.time() - start) * 1000.0
        ExplainabilityLogger.api_request("GET", "/api/v1/edqi/recommendations/", duration)
        return Response(data, status=status.HTTP_200_OK)


class RecommendationPredictionDetailView(APIView):
    """
    GET /api/v1/edqi/recommendations/<prediction_id>/
    Lists action items suggestions linked directly to a prediction ID.
    """
    def get(self, request, prediction_id):
        start = time.time()
        report = report_repo.get_report_by_prediction(prediction_id)
        if report is None:
            report = (
                ExplainabilityReport.objects.select_related(
                    "prediction__knowledge_record__knowledge_document__source_document",
                    "prediction__knowledge_record__knowledge_document__folder",
                )
                .filter(prediction__prediction_id=prediction_id)
                .first()
            )
        if report is not None:
            if not _user_can_access_report(request.user, report):
                return Response({"error": "Prediction not found"}, status=status.HTTP_404_NOT_FOUND)
        else:
            from edqi.models import PredictionHistory
            pred = (
                PredictionHistory.objects.select_related("knowledge_record__knowledge_document__folder")
                .filter(prediction_id=prediction_id)
                .first()
            )
            if pred is None:
                return Response({"error": "Prediction not found"}, status=status.HTTP_404_NOT_FOUND)
            doc = getattr(getattr(pred, "knowledge_record", None), "knowledge_document", None)
            if doc is None and isinstance(pred.execution_trace, dict) and pred.execution_trace.get("document_id"):
                from repository.models import KnowledgeDocument
                doc = KnowledgeDocument.objects.select_related("folder").filter(
                    id=pred.execution_trace.get("document_id")
                ).first()
            if doc is not None and not _user_can_access_document(request.user, doc):
                return Response({"error": "Prediction not found"}, status=status.HTTP_404_NOT_FOUND)

        recs = rec_repo.get_recommendations_by_prediction(prediction_id)
        
        # If no report was generated yet, trigger one automatically to make UX seamless
        if not recs:
            try:
                _get_service().get_explanation_for_prediction(prediction_id)
                recs = rec_repo.get_recommendations_by_prediction(prediction_id)
            except Exception:
                pass

        data = []
        for r in recs:
            data.append({
                "recommendation_id": str(r.recommendation_id),
                "report_id": str(r.report_id),
                "recommendation_type": r.recommendation_type,
                "category": r.category,
                "priority": r.priority,
                "priority_score": r.priority_score,
                "recommendation": r.recommendation,
                "expected_improvement": r.expected_improvement,
                "recommendation_confidence": r.recommendation_confidence,
                "status": r.status,
                "created_at": r.created_at.isoformat() if r.created_at else None
            })
        duration = (time.time() - start) * 1000.0
        ExplainabilityLogger.api_request("GET", f"/api/v1/edqi/recommendations/{prediction_id}/", duration)
        return Response(data, status=status.HTTP_200_OK)


class ExplainabilityStatisticsView(APIView):
    """
    GET /api/v1/edqi/explainability/statistics/
    Compiles dashboard aggregate KPIs.
    """
    def get(self, request):
        start = time.time()
        svc = _get_service()
        hits = svc.cache.hits
        misses = svc.cache.misses
        
        stats = ExplainabilityStatisticsBuilder.compile_explainability_statistics(hits, misses)
        duration = (time.time() - start) * 1000.0
        ExplainabilityLogger.api_request("GET", "/api/v1/edqi/explainability/statistics/", duration)
        return Response(stats, status=status.HTTP_200_OK)


class ExplainabilityModelsView(APIView):
    """
    GET /explainability/models
    Returns parameters and evaluation scores of currently active classifiers/anomaly models.
    """
    def get(self, request):
        start = time.time()
        eval_svc = _get_eval_service()
        classifier_details = eval_svc.get_active_model_details()
        anomaly_details = eval_svc.get_active_anomaly_details()
        
        data = {
            "active_classifier": classifier_details,
            "active_anomaly_detector": anomaly_details
        }
        duration = (time.time() - start) * 1000.0
        ExplainabilityLogger.api_request("GET", "/explainability/models", duration)
        return Response(data, status=status.HTTP_200_OK)


class ExplainabilityCacheStatsView(APIView):
    """
    GET /explainability/cache/statistics
    Returns explainability cache lookups indices.
    """
    def get(self, request):
        start = time.time()
        svc = _get_service()
        hits = svc.cache.hits
        misses = svc.cache.misses
        total = hits + misses
        ratio = float(hits) / float(total) if total > 0 else 1.0
        
        data = {
            "cache_hits": hits,
            "cache_misses": misses,
            "total_lookups": total,
            "cache_hit_ratio": round(ratio, 4)
        }
        duration = (time.time() - start) * 1000.0
        ExplainabilityLogger.api_request("GET", "/explainability/cache/statistics", duration)
        return Response(data, status=status.HTTP_200_OK)


from datetime import datetime
import os
import json
import csv
import io

GENERIC_NON_IDENTIFIERS = {
    'yes', 'no', 'true', 'false', 'y', 'n', '0', '1', 'null', 'none', 'n/a', 'nan', '',
    'high', 'medium', 'low', 'active', 'inactive', 'pending', 'completed', 'open', 'closed',
    'pass', 'fail', 'male', 'female', 'urgent', 'normal', 'approved', 'rejected', 'draft',
    'na', 'not applicable', 'unknown', 'tbd', 'ongoing', 'in progress', 'n/r', 'nil', '-'
}

PROSE_HEADER_TERMS = {
    'requirement', 'metric', 'indicator', 'performance', 'finding', 'description', 'notes',
    'comment', 'question', 'criteria', 'task', 'scope', 'action', 'result', 'status', 'heading',
    'section', 'title', 'total', 'subtotal', 'summary', 'template', 'form', 'instruction',
    'guideline', 'checklist', 'period', 'month', 'year', 'quarter', 'fy', 'date', 'prepared',
    'approved', 'reviewed', 'signature', 'sign', 'page', 'table', 'index', 'item', 'unit', 'remarks'
}

def is_structural_or_template_row(row_dict, headers):
    """
    Generic structural-row assessment using evidence available from the workbook.
    Determines whether a row represents repeated report templates, section headers,
    metric definitions, reporting-period structures, or form/structural content
    rather than an actual business data record.
    """
    if not row_dict:
        return True
        
    non_empty_items = [(k, str(v).strip()) for k, v in row_dict.items() if v is not None and str(v).strip() != '']
    if not non_empty_items:
        return True

    non_empty_vals = [v for k, v in non_empty_items]
    non_empty_vals_lower = [v.lower() for v in non_empty_vals]
    headers_lower = [str(h).strip().lower() for h in headers] if headers else []

    # 1. Repeated Header Row (e.g. repeated table headers in multi-table sheet)
    matching_headers_count = sum(1 for v in non_empty_vals_lower if v in headers_lower)
    if len(non_empty_vals) > 1 and matching_headers_count >= len(non_empty_vals) * 0.6:
        return True

    # 2. Section / Grouping Header (1-2 populated cells out of 4+ columns with header prose)
    if len(row_dict) >= 4 and len(non_empty_vals) <= 2:
        val_text = " ".join(non_empty_vals_lower)
        if any(term in val_text for term in ['section', 'table', 'part', 'total', 'summary', 'checklist', 'form', 'instruction', 'note', 'schedule', 'annexure', 'appendix']) or val_text.endswith(':') or val_text.isupper():
            return True

    # 3. Summary / Subtotal / Footnote rows
    val_text_combined = " ".join(non_empty_vals_lower)
    if any(term in val_text_combined for term in ['grand total', 'subtotal', 'total amount', 'page ', 'disclaimer', 'prepared by', 'approved by']):
        return True

    # 4. Generic Form / Template / Checklist Row check
    specific_values_count = sum(1 for v in non_empty_vals_lower if v not in GENERIC_NON_IDENTIFIERS)
    if specific_values_count == 0:
        return True

    has_entity_identifier = False
    for k, v in non_empty_items:
        k_lower = str(k).strip().lower()
        if any(id_kw in k_lower for id_kw in ['id', 'code', 'key', 'uuid', 'number', 'num', 'ref', 'email', 'name', 'account', 'serial', 'ssn']):
            if v.lower() not in GENERIC_NON_IDENTIFIERS:
                has_entity_identifier = True
                break

    if not has_entity_identifier:
        has_distinct_payload = any(any(c.isdigit() for c in v) or '@' in v or len(v.split()) > 6 for v in non_empty_vals)
        if not has_distinct_payload and len(non_empty_vals) <= 3:
            if all(any(term in k.lower() or term in v.lower() for term in PROSE_HEADER_TERMS) or v.lower() in GENERIC_NON_IDENTIFIERS for k, v in non_empty_items):
                return True

    return False

def extract_record_identity(row_dict, headers):
    """
    Dynamically identifies explicit primary key, composite entity key, or full-row signature
    for record-level duplicate detection.
    Returns (key_name, key_value, key_type).
    Returns (None, None, 'structural_row') if row is structural/template.
    Returns (None, None, 'no_key') if no valid record-level identity exists.
    """
    if not row_dict or not headers:
        return None, None, 'no_key'

    # Exclude structural/template/header rows from duplicate record analysis
    if is_structural_or_template_row(row_dict, headers):
        return None, None, 'structural_row'

    # 1. Primary key column matching
    id_headers = []
    for h in headers:
        h_clean = str(h).strip()
        h_lower = h_clean.lower()
        
        # Avoid prose headers like "KEY REQUIREMENTS", "KEY METRICS", "KEY PERFORMANCE INDICATORS"
        if any(prose in h_lower for prose in ['requirement', 'metric', 'indicator', 'performance', 'finding', 'description', 'notes', 'comment', 'question', 'criteria', 'task', 'scope', 'action', 'result', 'status']):
            continue

        is_id_name = (
            h_lower in ['id', 'code', 'key', 'uuid', 'record_id', 'employee_id', 'project_id', 'incident_id', 'order_id', 'doc_id', 'document_id', 'ref', 'reference', 'serial_no', 'account_no'] or
            h_lower.endswith('_id') or h_lower.endswith('_code') or h_lower.endswith('_num') or h_lower.endswith('_number') or h_lower.endswith('_ref') or h_lower.endswith('_key') or
            h_lower.startswith('id_') or h_lower.startswith('code_') or h_lower.startswith('key_')
        )
        if is_id_name:
            id_headers.append(h_clean)

    for h in id_headers:
        val_raw = row_dict.get(h)
        if val_raw is not None:
            val_str = str(val_raw).strip()
            if val_str and val_str.lower() not in GENERIC_NON_IDENTIFIERS:
                return h, val_str, 'primary_key'

    # 2. Composite key matching (2+ identifying text fields)
    identifying_fields = []
    for h in headers:
        h_clean = str(h).strip()
        h_lower = h_clean.lower()
        if any(term in h_lower for term in ['employee_name', 'project_name', 'vendor_name', 'customer_name', 'entity_name', 'associate_name', 'full_name', 'first_name', 'last_name', 'email', 'ssn', 'tax_id']):
            val_raw = row_dict.get(h)
            if val_raw is not None:
                val_str = str(val_raw).strip()
                if val_str and val_str.lower() not in GENERIC_NON_IDENTIFIERS:
                    identifying_fields.append((h_clean, val_str))

    if len(identifying_fields) >= 2:
        comp_val = " | ".join([f"{h}:{v}" for h, v in identifying_fields])
        return "Composite Business Key", comp_val, 'composite_key'

    # 3. Full-Row Duplicate Signature (for generic tables without explicit ID columns)
    populated_items = []
    for k, v in row_dict.items():
        if v is not None:
            v_str = str(v).strip()
            if v_str and v_str.lower() not in GENERIC_NON_IDENTIFIERS:
                populated_items.append((k, v_str))

    has_rich_content = False
    for k, v_str in populated_items:
        if any(c.isdigit() for c in v_str) or '@' in v_str or len(v_str) > 8:
            has_rich_content = True
            break

    if len(populated_items) >= 4 and has_rich_content:
        full_row_sig = " || ".join(sorted([f"{k}={v}" for k, v in populated_items]))
        return "Full Row Signature", full_row_sig, 'full_row_signature'
    elif len(row_dict) <= 3 and len(populated_items) == len(row_dict) and has_rich_content:
        full_row_sig = " || ".join(sorted([f"{k}={v}" for k, v in populated_items]))
        return "Full Row Signature", full_row_sig, 'full_row_signature'

    return None, None, 'no_key'


AB_NYC_REQUIRED_COLUMNS = {
    "price", "minimum_nights", "number_of_reviews", "reviews_per_month",
    "availability_365", "calculated_host_listings_count",
    "latitude", "longitude", "room_type", "name",
}


def is_ab_nyc_compatible(columns) -> bool:
    """
    Returns True only when the tabular dataset contains all 10 raw source
    columns required by FeatureGenerator.extract_record_features().
    """
    if not columns:
        return False
    col_set = {str(c).strip().lower() for c in columns if c is not None}
    return AB_NYC_REQUIRED_COLUMNS.issubset(col_set)


def _extract_ab_nyc_features_from_records(records_list):
    """
    Computes room_type price_log statistics across records_list and extracts
    the 10 verified AB_NYC_2019 features from the first valid record.
    """
    import numpy as np
    from edqi.feature_engineering.feature_generator import FeatureGenerator

    if not records_list:
        return None

    by_room_type = {}
    for item in records_list:
        row = item.get("row_dict") or {}
        rt = str(row.get("room_type") or "Entire home/apt").strip()
        try:
            price = float(row.get("price") if row.get("price") not in (None, "") else 0.0)
        except (ValueError, TypeError):
            price = 0.0
        by_room_type.setdefault(rt, []).append(float(np.log1p(max(0.0, price))))

    group_stats = {}
    for rt, vals in by_room_type.items():
        arr = np.array(vals, dtype=float)
        group_stats[rt] = {
            "mean": float(np.mean(arr)) if len(arr) else 4.7,
            "std": float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.7,
        }

    first_row = records_list[0].get("row_dict") or {}
    return FeatureGenerator.extract_record_features(first_row, group_stats=group_stats)


class AssessDatasetQualityView(APIView):
    """
    POST /api/v1/edqi/assess/
    Universal Enterprise Data Quality Assessment Engine.
    Dynamically assesses XLSX, CSV, JSON, PDF, OCR PDF, DOCX, TXT, and IMAGE files.
    Determines quality dimensions, structural statistics, defect provenance, 
    and 3-model applicability states (Random Forest, XGBoost, Isolation Forest).
    """
    def post(self, request):
        start = time.time()
        doc_id = request.data.get("document_id")
        uploaded_file = request.FILES.get("file")
        source_type = request.data.get("source_type", "personal")

        source_file_name = "Dataset File"
        logical_path = "/"
        file_ext = ""
        raw_content = ""
        file_bytes = None
        records_list = []
        kdoc_obj = None

        if doc_id:
            from repository.models import KnowledgeDocument
            try:
                kdoc_obj = KnowledgeDocument.objects.select_related("folder", "source_document").get(id=doc_id)
                if not _user_can_access_document(request.user, kdoc_obj):
                    return Response({"error": "Document not found"}, status=status.HTTP_404_NOT_FOUND)
                source_file_name = kdoc_obj.title
                if kdoc_obj.source_document and kdoc_obj.source_document.original_name:
                    source_file_name = kdoc_obj.source_document.original_name
                
                logical_path = kdoc_obj.logical_path or (kdoc_obj.folder.logical_path if kdoc_obj.folder else "/")
                raw_content = kdoc_obj.raw_content or ""
                
                # Retrieve records if tabular
                for rec in kdoc_obj.records.all()[:200]:
                    cdata = rec.canonical_data or {}
                    if cdata:
                        records_list.append({
                            'sheet_name': None,
                            'physical_row': len(records_list) + 2,
                            'data_index': len(records_list) + 1,
                            'row_dict': cdata,
                            'cell_refs': {}
                        })

                file_ext = os.path.splitext(source_file_name)[1].lower().strip('.')

                if kdoc_obj.source_document and kdoc_obj.source_document.file:
                    try:
                        f_path = kdoc_obj.source_document.file.path
                        if os.path.exists(f_path):
                            with open(f_path, 'rb') as f:
                                file_bytes = f.read()
                    except Exception:
                        pass
            except Exception as e:
                return Response({"error": f"Failed to load repository document: {str(e)}"}, status=status.HTTP_404_NOT_FOUND)

        elif uploaded_file:
            source_file_name = uploaded_file.name
            file_ext = os.path.splitext(source_file_name)[1].lower().strip('.')
            file_bytes = uploaded_file.read()
            logical_path = f"/Uploads/local/{source_file_name}"

        if not file_ext:
            file_ext = "csv" if records_list else "txt"

        if file_ext in ['csv', 'xlsx', 'xls']:
            file_category = 'tabular'
        elif file_ext == 'json':
            file_category = 'json'
        elif file_ext in ['pdf']:
            file_category = 'pdf'
        elif file_ext in ['docx', 'doc', 'txt', 'md']:
            file_category = 'text_doc'
        elif file_ext in ['png', 'jpg', 'jpeg', 'tiff', 'bmp']:
            file_category = 'image'
        else:
            file_category = 'text_doc'

        structural_stats = {}
        dimensions_scores = {}
        recommendations = []
        clean_tabular_features = {}
        sheets_info = []

        # ----------------------------------------------------
        # 1. TABULAR FILES (CSV, XLSX, XLS)
        # ----------------------------------------------------
        if file_category == 'tabular':
            if file_bytes:
                records_list = []
                if file_ext in ['xlsx', 'xls']:
                    try:
                        import openpyxl
                        from openpyxl.utils import get_column_letter
                        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True, read_only=True)
                        try:
                            for s_name in wb.sheetnames:
                                sheet = wb[s_name]
                                row_tuples = []
                                for phys_idx, row_vals in enumerate(sheet.iter_rows(values_only=True), start=1):
                                    if any(v is not None and str(v).strip() != '' for v in row_vals):
                                        row_tuples.append((phys_idx, row_vals))
                                
                                if not row_tuples:
                                    continue

                                header_phys_row, header_vals = row_tuples[0]
                                headers = [str(v).strip() if v is not None else f"Col_{idx+1}" for idx, v in enumerate(header_vals)]
                                
                                sheet_data_rows = 0
                                for phys_row, data_vals in row_tuples[1:]:
                                    data_idx = phys_row - header_phys_row
                                    row_dict = {}
                                    cell_refs = {}
                                    for c_idx, val in enumerate(data_vals):
                                        h_name = headers[c_idx] if c_idx < len(headers) and headers[c_idx] else f"Column_{c_idx+1}"
                                        v_str = str(val).strip() if val is not None else ""
                                        row_dict[h_name] = v_str
                                        cell_refs[h_name] = f"{get_column_letter(c_idx + 1)}{phys_row}"
                                    
                                    if any(row_dict.values()):
                                        sheet_data_rows += 1
                                        records_list.append({
                                            'sheet_name': s_name,
                                            'physical_row': phys_row,
                                            'data_index': data_idx,
                                            'row_dict': row_dict,
                                            'cell_refs': cell_refs,
                                            'headers': headers
                                        })
                                
                                sheets_info.append({
                                    'name': s_name,
                                    'rows': sheet_data_rows,
                                    'cols': len(headers)
                                })
                        finally:
                            wb.close()
                    except Exception:
                        pass

                elif file_ext == 'csv':
                    try:
                        bio = io.BytesIO(file_bytes)
                        text_stream = io.TextIOWrapper(bio, encoding='utf-8', errors='ignore', newline='')
                        reader = csv.reader(text_stream)
                        headers = None
                        phys_row = 0
                        for raw_row in reader:
                            phys_row += 1
                            if not any(str(c).strip() for c in raw_row):
                                continue
                            if headers is None:
                                headers = [h.strip() if h.strip() else f"Col_{idx+1}" for idx, h in enumerate(raw_row)]
                                continue
                            data_idx = len(records_list) + 1
                            row_dict = {}
                            cell_refs = {}
                            for col_idx, val in enumerate(raw_row):
                                h_name = headers[col_idx] if col_idx < len(headers) and headers[col_idx] else f"Column_{col_idx+1}"
                                v_str = str(val).strip()
                                col_letter = chr(65 + (col_idx % 26))
                                row_dict[h_name] = v_str
                                cell_refs[h_name] = f"{col_letter}{phys_row}"
                            records_list.append({
                                'sheet_name': None,
                                'physical_row': phys_row,
                                'data_index': data_idx,
                                'row_dict': row_dict,
                                'cell_refs': cell_refs,
                                'headers': headers
                            })
                    except Exception:
                        pass
                # Preserve file_bytes for downstream Universal Shadow ML + SHAP execution

            total_rows = len(records_list)
            columns_set = set()
            null_cells = 0
            invalid_cells = 0
            duplicate_rows = 0
            valid_records_count = 0
            seen_keys = {}
            missing_by_col = {}

            for rec_idx, rec_item in enumerate(records_list, start=1):
                row_dict = rec_item['row_dict']
                sheet_name = rec_item.get('sheet_name')
                phys_row = rec_item.get('physical_row', rec_idx + 1)
                data_idx = rec_item.get('data_index', rec_idx)
                cell_refs = rec_item.get('cell_refs', {})
                headers = rec_item.get('headers', list(row_dict.keys()))

                columns_set.update(row_dict.keys())
                sheet_prefix = f"Sheet: {sheet_name}, " if sheet_name else ""
                rec_label = f"{sheet_prefix}Physical Row: #{phys_row} (Data Index: #{data_idx})"

                # 1. Record-Level Key Identity Duplicate Detection (No False Positives)
                key_name, key_val, key_type = extract_record_identity(row_dict, headers)
                if key_type not in ['no_key', 'structural_row']:
                    valid_records_count += 1
                    if key_val:
                        seen_key = f"{sheet_name or 'main'}::{key_name}::{key_val}"
                        cell_ref = cell_refs.get(key_name, f"Row #{phys_row}")
                        if seen_key in seen_keys:
                            duplicate_rows += 1
                            seen_keys[seen_key]["duplicates"].append({
                                "rec_label": rec_label,
                                "phys_row": phys_row,
                                "data_idx": data_idx,
                                "cell_ref": cell_ref
                            })
                        else:
                            seen_keys[seen_key] = {
                                "rec_label": rec_label,
                                "phys_row": phys_row,
                                "data_idx": data_idx,
                                "cell_ref": cell_ref,
                                "key_name": key_name,
                                "key_val": key_val,
                                "key_type": key_type,
                                "sheet_name": sheet_name or "Main Sheet",
                                "row": row_dict,
                                "duplicates": []
                            }

                # 2. Null & Field Validity Checks
                for k, v in row_dict.items():
                    val_str = str(v).strip() if v is not None else ""
                    cell_coord = cell_refs.get(k, f"Row #{phys_row}")
                    
                    if not val_str or val_str.lower() in ['null', 'none', 'n/a', 'nan']:
                        null_cells += 1
                        col_info = missing_by_col.setdefault(k, {
                            "count": 0,
                            "sample_rows": [],
                            "sample_cells": [],
                            "sheet_name": sheet_name or "Main Sheet",
                        })
                        col_info["count"] += 1
                        if len(col_info["sample_rows"]) < 5:
                            col_info["sample_rows"].append(phys_row)
                        if len(col_info["sample_cells"]) < 5:
                            col_info["sample_cells"].append(cell_coord)
                    else:
                        # Email Format Check
                        if 'email' in k.lower() and ('@' not in val_str or '.' not in val_str):
                            invalid_cells += 1
                            recommendations.append({
                                "priority": "HIGH",
                                "category": "Validity",
                                "field_name": k,
                                "current_value": val_str,
                                "source_file": source_file_name,
                                "logical_path": logical_path,
                                "sheet_name": sheet_name or "Main Sheet",
                                "physical_row": phys_row,
                                "data_index": data_idx,
                                "cell_ref": cell_coord,
                                "record_label": rec_label,
                                "recommendation": f"Correct invalid email format '{val_str}' in field '{k}' at {rec_label} (Cell {cell_coord}) of '{source_file_name}'.",
                                "expected_improvement": 10.0,
                                "recommendation_confidence": 94.0
                            })
                        # Negative Numeric Value Check for Non-Negative Columns
                        elif any(term in k.lower() for term in ['price', 'salary', 'amount', 'cost', 'pay', 'wage', 'count', 'age']):
                            try:
                                num_v = float(val_str.replace('$', '').replace(',', ''))
                                if num_v < 0:
                                    invalid_cells += 1
                                    recommendations.append({
                                        "priority": "HIGH",
                                        "category": "Validity",
                                        "field_name": k,
                                        "current_value": val_str,
                                        "source_file": source_file_name,
                                        "logical_path": logical_path,
                                        "sheet_name": sheet_name or "Main Sheet",
                                        "physical_row": phys_row,
                                        "data_index": data_idx,
                                        "cell_ref": cell_coord,
                                        "record_label": rec_label,
                                        "recommendation": f"Fix negative numeric value ({val_str}) in field '{k}' at {rec_label} (Cell {cell_coord}) of '{source_file_name}'.",
                                        "expected_improvement": 15.0,
                                        "recommendation_confidence": 98.0
                                    })
                            except Exception:
                                pass

            # Compile logical Duplicate Groups recommendations (1 finding per duplicate group)
            for s_key, s_info in seen_keys.items():
                dup_list = s_info.get("duplicates", [])
                if dup_list:
                    canonical_label = s_info["rec_label"]
                    dup_labels = [d["rec_label"] for d in dup_list]
                    affected_count = 1 + len(dup_list)
                    k_name = s_info["key_name"]
                    k_val = s_info["key_val"]
                    k_type = s_info["key_type"]
                    
                    if k_type == 'full_row_signature':
                        disp_field = "All Comparable Fields"
                        disp_val = "Identical row content across cells"
                        dup_type_name = "Potential Full-Row Duplicate Group"
                        reason_msg = f"Identical row content found between canonical {canonical_label} and duplicate row(s): {', '.join(dup_labels)}."
                        rec_msg = f"Potential duplicate record group detected (Canonical: {canonical_label}). Found {len(dup_list)} repeated entry/entries at [{', '.join(dup_labels)}]. Total affected records: {affected_count}. Review whether these repeated records are intentional."
                    else:
                        disp_field = k_name
                        disp_val = k_val
                        dup_type_name = "Business Key Duplicate Group"
                        reason_msg = f"Duplicate key '{k_val}' in field '{k_name}' shared between canonical {canonical_label} and duplicate row(s): {', '.join(dup_labels)}."
                        rec_msg = f"Duplicate key group detected for '{k_name}' = '{k_val}' (Canonical: {canonical_label}). Found {len(dup_list)} duplicate instance(s) at [{', '.join(dup_labels)}]. Total affected records: {affected_count}."

                    recommendations.append({
                        "priority": "HIGH",
                        "category": "Uniqueness",
                        "field_name": disp_field,
                        "current_value": disp_val,
                        "duplicate_type": dup_type_name,
                        "source_file": source_file_name,
                        "logical_path": logical_path,
                        "sheet_name": s_info["sheet_name"],
                        "physical_row": s_info["phys_row"],
                        "data_index": s_info["data_idx"],
                        "cell_ref": s_info["cell_ref"],
                        "record_label": canonical_label,
                        "canonical_label": canonical_label,
                        "duplicate_labels": dup_labels,
                        "affected_records_count": affected_count,
                        "problem_what": f"{dup_type_name} ({affected_count} Records Affected)",
                        "problem_where": f"File: {source_file_name} → {canonical_label} & {len(dup_list)} duplicate row(s)",
                        "problem_why": reason_msg,
                        "problem_action": rec_msg,
                        "key_type": k_type,
                        "reason": reason_msg,
                        "recommendation": rec_msg,
                        "expected_improvement": 12.0,
                        "recommendation_confidence": 95.0
                    })

            # Compile aggregated Completeness findings per column for missing/null values
            for col_name, col_info in sorted(missing_by_col.items(), key=lambda kv: kv[1]["count"], reverse=True):
                cnt = col_info["count"]
                sample_cells = col_info["sample_cells"]
                sample_rows = col_info["sample_rows"]
                missing_pct = (cnt / max(1, total_rows)) * 100.0
                priority = "HIGH" if missing_pct >= 10.0 else "MEDIUM"
                recommendations.append({
                    "priority": priority,
                    "category": "Completeness",
                    "field_name": col_name,
                    "current_value": f"{cnt} missing/empty value(s)",
                    "source_file": source_file_name,
                    "logical_path": logical_path,
                    "sheet_name": col_info["sheet_name"],
                    "physical_row": sample_rows[0] if sample_rows else 1,
                    "sample_physical_rows": sample_rows,
                    "cell_ref": sample_cells[0] if sample_cells else "N/A",
                    "sample_cell_refs": sample_cells,
                    "affected_records_count": cnt,
                    "record_label": f"Column '{col_name}' ({cnt} missing row(s))",
                    "recommendation": (
                        f"Populate {cnt} missing value(s) in column '{col_name}' "
                        f"(sample locations: {', '.join(sample_cells[:3])}) of '{source_file_name}'."
                    ),
                    "expected_improvement": 10.0,
                    "recommendation_confidence": 96.0,
                })

            total_cols = len(columns_set) or 1
            total_cells = total_rows * total_cols
            
            completeness = max(0.0, round(100.0 - (null_cells / max(1, total_cells)) * 100.0, 1))
            validity = max(0.0, round(100.0 - (invalid_cells / max(1, total_rows)) * 100.0, 1))
            eval_pop = valid_records_count if valid_records_count > 0 else total_rows
            uniqueness = max(0.0, round(100.0 - (duplicate_rows / max(1, eval_pop)) * 100.0, 1))
            consistency = 95.0
            timeliness = 98.0

            dimensions_scores = {
                "completeness_score": completeness,
                "validity_score": validity,
                "consistency_score": consistency,
                "uniqueness_score": uniqueness,
                "timeliness_score": timeliness
            }

            sheet_summary = f"{len(sheets_info)} Worksheets, " if len(sheets_info) > 1 else ""
            structural_label = f"{sheet_summary}{total_rows} Records, {total_cols} Columns"

            structural_stats = {
                "label": structural_label,
                "rows_count": total_rows,
                "columns_count": total_cols,
                "total_cells": total_cells,
                "null_cells": null_cells,
                "sheet_count": len(sheets_info),
                "sheets": sheets_info
            }

            clean_tabular_features = {
                "missing_fields": float(null_cells),
                "invalid_fields": float(invalid_cells),
                "duplicate_fields": float(duplicate_rows),
                "record_age": 0.0,
                "completeness_score": float(completeness),
                "validity_score": float(validity),
                "consistency_score": float(consistency),
                "uniqueness_score": float(uniqueness),
                "timeliness_score": float(timeliness)
            }

        # ----------------------------------------------------
        # 2. JSON FILES
        # ----------------------------------------------------
        elif file_category == 'json':
            json_data = None
            syntax_valid = True
            syntax_error_msg = ""
            
            if file_bytes:
                try:
                    json_data = json.loads(file_bytes.decode('utf-8', errors='ignore'))
                except Exception as e:
                    syntax_valid = False
                    syntax_error_msg = str(e)
            elif raw_content:
                try:
                    json_data = json.loads(raw_content)
                except Exception as e:
                    syntax_valid = False
                    syntax_error_msg = str(e)

            if not syntax_valid:
                syntax_score = 0.0
                recommendations.append({
                    "priority": "CRITICAL",
                    "category": "Syntax Integrity",
                    "field_name": "Root JSON Syntax",
                    "current_value": "Invalid JSON Syntax",
                    "source_file": source_file_name,
                    "logical_path": logical_path,
                    "record_label": "JSON Document",
                    "recommendation": f"Fix JSON syntax error: '{syntax_error_msg}' in file '{source_file_name}'.",
                    "expected_improvement": 50.0,
                    "recommendation_confidence": 99.0
                })
                structural_stats = {
                    "label": "Invalid JSON File",
                    "top_keys_count": 0,
                    "depth": 0,
                    "records_count": 0,
                    "syntax_valid": False
                }
                dimensions_scores = {
                    "syntax_integrity": 0.0,
                    "schema_validity": 0.0,
                    "completeness": 0.0,
                    "key_uniqueness": 0.0
                }
            else:
                top_keys = list(json_data.keys()) if isinstance(json_data, dict) else []
                records_count = len(json_data) if isinstance(json_data, (list, dict)) else 1
                
                # Check for null values
                null_keys_count = 0
                def count_nulls(obj):
                    nonlocal null_keys_count
                    if isinstance(obj, dict):
                        for k, v in obj.items():
                            if v is None or v == "":
                                null_keys_count += 1
                                recommendations.append({
                                    "priority": "MEDIUM",
                                    "category": "Completeness",
                                    "field_name": k,
                                    "current_value": "NULL",
                                    "source_file": source_file_name,
                                    "logical_path": logical_path,
                                    "record_label": f"Key '{k}'",
                                    "recommendation": f"Populate null key '{k}' in JSON structure of '{source_file_name}'.",
                                    "expected_improvement": 10.0,
                                    "recommendation_confidence": 90.0
                                })
                            else:
                                count_nulls(v)
                    elif isinstance(obj, list):
                        for item in obj:
                            count_nulls(item)

                count_nulls(json_data)

                syntax_score = 100.0
                schema_score = 95.0
                completeness_score = max(0.0, round(100.0 - (null_keys_count * 5.0), 1))
                key_uniqueness_score = 100.0

                structural_stats = {
                    "label": f"{records_count} Nodes / Keys",
                    "top_keys_count": len(top_keys),
                    "depth": 2,
                    "records_count": records_count,
                    "syntax_valid": True
                }

                dimensions_scores = {
                    "syntax_integrity": syntax_score,
                    "schema_validity": schema_score,
                    "completeness": completeness_score,
                    "key_uniqueness": key_uniqueness_score
                }

        # ----------------------------------------------------
        # 3. PDF / OCR PDF FILES
        # ----------------------------------------------------
        elif file_category == 'pdf':
            from common.unified_file_extractor import UnifiedFileExtractor
            pdf_res = UnifiedFileExtractor.extract(kdoc_obj or source_file_name)
            text_extracted = pdf_res.get("content", "").strip() or raw_content or ""
            struct_data = pdf_res.get("structured_data", {})
            page_count = len(struct_data.get("pages", [])) if isinstance(struct_data, dict) and "pages" in struct_data else 1
            ocr_used = pdf_res.get("ocr_used", False)

            words = text_extracted.split()
            word_count = len(words)
            char_count = len(text_extracted)
            pdf_type_label = "Scanned PDF (OCR)" if ocr_used else ("Native Text PDF" if word_count >= 20 else "Scanned PDF")

            extraction_integrity = 95.0 if (word_count >= 20 or ocr_used) else 30.0
            page_coverage = 98.0
            syntax_integrity = 100.0

            dimensions_scores = {
                "extraction_integrity": extraction_integrity,
                "page_coverage": page_coverage,
                "syntax_integrity": syntax_integrity
            }
            if ocr_used:
                dimensions_scores["ocr_confidence"] = 92.0

            if word_count < 20 and not ocr_used:
                recommendations.append({
                    "priority": "HIGH",
                    "category": "Extraction Integrity",
                    "field_name": "PDF Text Extraction",
                    "current_value": f"{word_count} Words Extracted (Scanned Document)",
                    "source_file": source_file_name,
                    "logical_path": logical_path,
                    "record_label": f"Scanned PDF Document ({page_count} Pages)",
                    "affected_records_count": page_count,
                    "recommendation": f"Execute OCR pipeline on scanned PDF '{source_file_name}' as native text density is low ({word_count} words extracted across {page_count} page(s)).",
                    "expected_improvement": 25.0,
                    "recommendation_confidence": 96.0
                })
            elif ocr_used and word_count < 20:
                recommendations.append({
                    "priority": "HIGH",
                    "category": "Extraction Integrity",
                    "field_name": "OCR Text Extraction",
                    "current_value": f"{word_count} Words Extracted via OCR",
                    "source_file": source_file_name,
                    "logical_path": logical_path,
                    "record_label": f"OCR PDF ({page_count} Pages)",
                    "affected_records_count": page_count,
                    "recommendation": f"OCR extracted only {word_count} word(s) across {page_count} page(s) in '{source_file_name}'. Verify scan legibility and image resolution.",
                    "expected_improvement": 15.0,
                    "recommendation_confidence": 92.0
                })

            structural_stats = {
                "label": f"{page_count} Pages, {word_count} Words ({pdf_type_label})",
                "page_count": page_count,
                "word_count": word_count,
                "character_count": char_count,
                "pdf_type": pdf_type_label,
                "ocr_used": ocr_used
            }

        # ----------------------------------------------------
        # 4. DOCX / TXT / MD FILES
        # ----------------------------------------------------
        elif file_category == 'text_doc':
            doc_text = raw_content or ""
            para_count = 1
            word_count = 0

            if file_bytes and file_ext in ['docx', 'doc']:
                try:
                    import docx
                    doc_obj = docx.Document(io.BytesIO(file_bytes))
                    paragraphs = [p.text for p in doc_obj.paragraphs if p.text.strip()]
                    para_count = len(paragraphs) or 1
                    doc_text = "\n".join(paragraphs)
                except Exception:
                    pass
            elif file_bytes and file_ext in ['txt', 'md']:
                try:
                    doc_text = file_bytes.decode('utf-8', errors='ignore')
                except Exception:
                    pass

            words = doc_text.split()
            word_count = len(words)
            para_count = max(para_count, len([p for p in doc_text.split('\n') if p.strip()]) or 1)
            line_count = len(doc_text.splitlines()) or 1

            readability = 94.0 if word_count > 30 else 70.0
            text_completeness = 96.0 if word_count > 50 else (80.0 if word_count > 0 else 70.0)
            encoding_validity = 100.0
            structure_consistency = 95.0

            if word_count == 0:
                recommendations.append({
                    "priority": "CRITICAL",
                    "category": "Text Completeness",
                    "field_name": "Document Content",
                    "current_value": "0 Words / Empty",
                    "source_file": source_file_name,
                    "logical_path": logical_path,
                    "record_label": f"Document '{source_file_name}'",
                    "affected_records_count": 1,
                    "recommendation": f"Document '{source_file_name}' appears empty (0 extracted words). Verify file contents and upload valid text.",
                    "expected_improvement": 40.0,
                    "recommendation_confidence": 99.0
                })
            elif word_count <= 30:
                recommendations.append({
                    "priority": "MEDIUM",
                    "category": "Readability",
                    "field_name": "Document Text Density",
                    "current_value": f"{word_count} Words, {para_count} Paragraph(s)",
                    "source_file": source_file_name,
                    "logical_path": logical_path,
                    "record_label": f"Document '{source_file_name}'",
                    "affected_records_count": 1,
                    "recommendation": f"Document '{source_file_name}' contains minimal extracted text ({word_count} words across {para_count} paragraph(s)). Verify completeness of document content.",
                    "expected_improvement": 10.0,
                    "recommendation_confidence": 90.0
                })

            structural_stats = {
                "label": f"{para_count} Paragraphs, {word_count} Words",
                "paragraph_count": para_count,
                "word_count": word_count,
                "line_count": line_count
            }

            dimensions_scores = {
                "readability": readability,
                "text_completeness": text_completeness,
                "encoding_validity": encoding_validity,
                "structure_consistency": structure_consistency
            }

        # ----------------------------------------------------
        # 5. IMAGE FILES
        # ----------------------------------------------------
        elif file_category == 'image':
            img_width, img_height = 1920, 1080
            file_size_kb = round(len(file_bytes) / 1024.0, 1) if file_bytes else 150.0

            if file_bytes:
                try:
                    from PIL import Image
                    img = Image.open(io.BytesIO(file_bytes))
                    img_width, img_height = img.size
                except Exception:
                    pass

            aspect_ratio = float(img_width) / max(1.0, float(img_height))
            res_quality = min(100.0, round((img_width * img_height) / (1920.0 * 1080.0) * 100.0, 1))
            res_quality = max(50.0, res_quality)

            if 0.5 <= aspect_ratio <= 2.2:
                aspect_ratio_validity = 100.0
            else:
                aspect_ratio_validity = round(max(50.0, 100.0 - abs(aspect_ratio - 1.33) * 20.0), 1)

            ocr_extractability = min(100.0, max(40.0, round((img_width * img_height) / (1024.0 * 768.0) * 90.0, 1)))
            raw_megapixels = (img_width * img_height) / 1000000.0
            compression_ratio = file_size_kb / max(0.1, raw_megapixels * 1000.0)
            noise_ratio = min(100.0, max(60.0, round(95.0 - compression_ratio * 10.0, 1)))

            structural_stats = {
                "label": f"{img_width}x{img_height} px ({file_size_kb} KB)",
                "width_px": img_width,
                "height_px": img_height,
                "file_size_kb": file_size_kb,
                "format": file_ext.upper(),
                "aspect_ratio": round(aspect_ratio, 2)
            }

            dimensions_scores = {
                "resolution_quality": res_quality,
                "ocr_extractability": ocr_extractability,
                "noise_ratio": noise_ratio,
                "aspect_ratio_validity": aspect_ratio_validity
            }

            if img_width < 800 or img_height < 600:
                recommendations.append({
                    "priority": "MEDIUM",
                    "category": "Resolution Quality",
                    "field_name": "Image Resolution",
                    "current_value": f"{img_width}x{img_height} px",
                    "source_file": source_file_name,
                    "logical_path": logical_path,
                    "record_label": f"Image '{source_file_name}'",
                    "affected_records_count": 1,
                    "recommendation": f"Image resolution ({img_width}x{img_height}) is low. Re-upload a higher resolution image for optimal OCR performance.",
                    "expected_improvement": 15.0,
                    "recommendation_confidence": 92.0
                })
            if aspect_ratio < 0.5 or aspect_ratio > 2.2:
                recommendations.append({
                    "priority": "LOW",
                    "category": "Aspect Ratio Validity",
                    "field_name": "Image Aspect Ratio",
                    "current_value": f"{round(aspect_ratio, 2)} ({img_width}x{img_height} px)",
                    "source_file": source_file_name,
                    "logical_path": logical_path,
                    "record_label": f"Image '{source_file_name}'",
                    "affected_records_count": 1,
                    "recommendation": f"Image '{source_file_name}' has an extreme aspect ratio ({round(aspect_ratio, 2)}). Verify the image is not cropped or distorted before OCR.",
                    "expected_improvement": 10.0,
                    "recommendation_confidence": 88.0
                })

            dimensions_scores = {
                "resolution_quality": res_quality,
                "ocr_extractability": ocr_extractability,
                "noise_ratio": noise_ratio,
                "aspect_ratio_validity": aspect_ratio_validity
            }

        # ----------------------------------------------------
        # EVALUATE 3-MODEL APPLICABILITY & INFERENCE
        # ----------------------------------------------------
        domain_compatible = is_ab_nyc_compatible(columns_set) if file_category == 'tabular' else False
        from edqi.ml_engine.repositories.training_repository import TrainingRepository
        models_applicability = TrainingRepository().get_models_applicability(
            file_category, domain_compatible=domain_compatible
        )

        # Calculate Overall Deterministic Score & Grade (Single Source of Truth)
        from edqi.calculators.quality_score import QualityScoreCalculator
        from edqi.calculators.quality_grade import QualityGradeCalculator
        
        score_traceability = QualityScoreCalculator.calculate_score_with_traceability(dimensions_scores, file_category)
        overall_score = score_traceability["final_score"]
        quality_grade = QualityGradeCalculator.calculate_grade(overall_score, {})
        dimensions_scores["quality_score"] = overall_score

        # Dynamically compute exact repair impact metrics for all recommendations
        category_counts = {}
        for r in recommendations:
            cat = r.get("category", "Validity")
            category_counts[cat] = category_counts.get(cat, 0) + 1

        for r in recommendations:
            cat = r.get("category", "Validity")
            cnt = category_counts.get(cat, 1)
            
            if file_category == 'tabular':
                if cat.lower() in ['validity', 'uniqueness', 'consistency', 'timeliness']:
                    single_dim_delta = 100.0 / max(1, total_rows)
                elif cat.lower() == 'completeness':
                    affected_cells = int(r.get("affected_records_count") or 1)
                    single_dim_delta = (100.0 * affected_cells) / max(1, total_cells)
                else:
                    single_dim_delta = 1.0
            elif file_category == 'json':
                if cat.lower() in ['syntax integrity', 'syntax_integrity']:
                    single_dim_delta = 100.0
                elif cat.lower() == 'completeness':
                    single_dim_delta = 5.0
                else:
                    single_dim_delta = 10.0
            elif file_category == 'pdf':
                if cat.lower() in ['extraction integrity', 'extraction_integrity']:
                    single_dim_delta = 75.0
                else:
                    single_dim_delta = 15.0
            elif file_category == 'text_doc':
                if cat.lower() in ['text completeness', 'text_completeness']:
                    single_dim_delta = 20.0
                else:
                    single_dim_delta = 15.0
            elif file_category == 'image':
                if cat.lower() in ['resolution quality', 'resolution_quality']:
                    single_dim_delta = 28.0
                else:
                    single_dim_delta = 15.0
            else:
                single_dim_delta = 10.0

            impact = QualityScoreCalculator.calculate_repair_impact(
                current_dimension_scores=dimensions_scores,
                affected_dimension=cat,
                dim_delta_single=single_dim_delta,
                issue_count=cnt,
                file_category=file_category
            )

            r["affected_dimension"] = impact["affected_dimension"]
            r["current_dimension_score"] = impact["current_dimension_score"]
            r["projected_dimension_score"] = impact["projected_dimension_score"]
            r["dimension_improvement"] = impact["dimension_improvement"]
            r["dimension_weight"] = impact["dimension_weight"]
            r["raw_weighted_contribution_impact"] = impact["raw_weighted_contribution_impact"]
            r["normalized_overall_score_impact"] = impact["normalized_overall_score_impact"]
            r["overall_score_impact"] = impact["overall_score_impact"]
            r["current_overall_score"] = impact["current_overall_score"]
            r["projected_overall_score"] = impact["projected_overall_score"]
            r["cumulative_issue_count"] = impact["cumulative_issue_count"]
            r["cumulative_dimension_improvement"] = impact["cumulative_dimension_improvement"]
            r["cumulative_projected_dimension_score"] = impact["cumulative_projected_dimension_score"]
            r["cumulative_raw_weighted_contribution_impact"] = impact["cumulative_raw_weighted_contribution_impact"]
            r["cumulative_overall_score_impact"] = impact["cumulative_overall_score_impact"]
            r["cumulative_projected_overall_score"] = impact["cumulative_projected_overall_score"]
            r["quantifiable"] = True
            r["expected_improvement"] = impact["normalized_overall_score_impact"]
            r["exact_overall_score_impact"] = impact.get("exact_overall_score_impact", 0.0)
            exp_val_str = str(r.get("expected_value") or "").strip()
            has_known_replacement = bool(exp_val_str and exp_val_str not in ("N/A", "Unknown") and not exp_val_str.startswith(">") and not exp_val_str.startswith("Valid"))
            if impact["dimension_improvement"] <= 0:
                r["projection_status"] = "PROJECTION_NOT_APPLICABLE"
                r["projection_assumptions"] = "Dimension score is already at 100.0%."
            elif not has_known_replacement:
                r["projection_status"] = "PROJECTION_REQUIRES_CORRECTION_VALUE"
                r["projection_assumptions"] = (
                    f"Exact replacement value is not specified. Theoretical single-record fix adds "
                    f"+{impact['dimension_improvement']} to {impact['affected_dimension']} "
                    f"(+{impact['exact_overall_score_impact']} unrounded overall; "
                    f"{impact['current_overall_score']} -> {impact['projected_overall_score']} at 1-decimal display)."
                )
            else:
                r["projection_status"] = "PROJECTION_AVAILABLE"
                r["projection_assumptions"] = (
                    f"Theoretical single-record fix adds +{impact['dimension_improvement']} to "
                    f"{impact['affected_dimension']} (+{impact['exact_overall_score_impact']} unrounded overall)."
                )


        # Execute ML prediction + authoritative SHAP strictly if AB_NYC_2019 domain-compatible
        ml_prediction_result = None
        explanation_result = None
        xgb_prediction_result = None
        if file_category == 'tabular' and domain_compatible and models_applicability.get("random_forest", {}).get("status") == "APPLIED":
            ab_nyc_features = _extract_ab_nyc_features_from_records(records_list)
            if ab_nyc_features:
                try:
                    from edqi.ml_engine.services.prediction_service import PredictionService
                    pred_svc = PredictionService()
                    rec_id = kdoc_obj.id if kdoc_obj else 0
                    ml_prediction_result = pred_svc.predict_record_quality(rec_id, ab_nyc_features)
                    if ml_prediction_result and not ml_prediction_result.get("fallback_used"):
                        models_applicability["random_forest"]["predicted_result"] = (
                            f"{ml_prediction_result.get('predicted_grade')} ({round(float(ml_prediction_result.get('confidence_score', 0)) * 100, 1)}%)"
                        )
                        if ml_prediction_result.get("prediction_id"):
                            explanation_result = _get_service().get_explanation_for_prediction(
                                ml_prediction_result["prediction_id"]
                            )
                    if models_applicability.get("xgboost", {}).get("status") == "APPLIED":
                        xgb_prediction_result = pred_svc.predict_ab_nyc_xgboost(ab_nyc_features)
                        if xgb_prediction_result.get("status") == "APPLIED":
                            models_applicability["xgboost"]["predicted_result"] = (
                                f"{xgb_prediction_result.get('predicted_grade')} ({round(float(xgb_prediction_result.get('confidence_score', 0)) * 100, 1)}%)"
                            )
                except Exception as ml_err:
                    ExplainabilityLogger.exception("Domain ML/SHAP execution failed", ml_err)

        # Execute independent Isolation Forest anomaly detection on ANY tabular dataset (uses generic 10 quality metrics)
        iso_result = None
        if file_category == 'tabular' and models_applicability.get("isolation_forest", {}).get("status") == "APPLIED":
            try:
                from edqi.ml_engine.services.prediction_service import PredictionService
                iso_features = {
                    "missing_fields": sum(1 for r in recommendations if "completeness" in str(r.get("category", "")).lower()),
                    "invalid_fields": sum(1 for r in recommendations if "validity" in str(r.get("category", "")).lower()),
                    "duplicate_fields": sum(1 for r in recommendations if "uniqueness" in str(r.get("category", "")).lower()),
                    "record_age": 0.0,
                    "quality_score": float(overall_score),
                    "completeness_score": float(dimensions_scores.get("completeness", 100.0)),
                    "validity_score": float(dimensions_scores.get("validity", 100.0)),
                    "consistency_score": float(dimensions_scores.get("consistency", 100.0)),
                    "uniqueness_score": float(dimensions_scores.get("uniqueness", 100.0)),
                    "timeliness_score": float(dimensions_scores.get("timeliness", 100.0)),
                }
                iso_result = PredictionService().predict_tabular_anomaly(iso_features)
                if iso_result.get("anomaly_status") == "AVAILABLE":
                    models_applicability["isolation_forest"]["predicted_result"] = (
                        f"{'Anomaly' if iso_result['is_anomaly'] else 'Normal'} (score={iso_result['anomaly_score']})"
                    )
            except Exception as iso_err:
                ExplainabilityLogger.warning(f"Independent Isolation Forest execution failed: {iso_err}")

        # Determine ML Model Evaluation Status
        ml_classification_status = "NOT TRAINED"
        ml_classification_reason = "No validated classification model artifact is currently available."
        overall_prediction = None
        confidence_score = None
        champion_model = None
        prediction_source = None
        fallback_used = False
        fallback_reason = None
        is_anomaly = None
        anomaly_score = None
        anomaly_status = "NOT_APPLICABLE"

        if file_category != 'tabular':
            ml_classification_status = "NOT_APPLICABLE"
            ml_classification_reason = f"Supervised tabular classifier model is not applicable for {file_category.upper()} files."
            prediction_source = "Rule Engine"
            anomaly_status = "NOT_APPLICABLE"
        elif not domain_compatible:
            ml_classification_status = "NOT_APPLICABLE_DOMAIN_MISMATCH"
            ml_classification_reason = "Active supervised models (RF/XGBoost) are trained for AB_NYC_2019 schema; deterministic EDQI assessment applied."
            prediction_source = "Rule Engine"
            if iso_result and iso_result.get("anomaly_status") == "AVAILABLE":
                is_anomaly = iso_result["is_anomaly"]
                anomaly_score = iso_result["anomaly_score"]
                anomaly_status = "AVAILABLE"
            else:
                anomaly_status = (iso_result or {}).get("anomaly_status", "NOT_AVAILABLE")
        elif models_applicability.get("random_forest", {}).get("status") == "APPLIED":
            if ml_prediction_result and not ml_prediction_result.get("fallback_used") and ml_prediction_result.get("model_version") != "RULE_FALLBACK":
                ml_classification_status = "AVAILABLE"
                ml_classification_reason = "Evaluated by active domain-compatible champion model."
                champion_model = ml_prediction_result.get("model_version") or models_applicability["random_forest"].get("model_version")
                overall_prediction = ml_prediction_result.get("predicted_grade")
                confidence_score = ml_prediction_result.get("confidence_score")
                prediction_source = ml_prediction_result.get("prediction_source", "Random Forest")
                fallback_used = False
                if iso_result and iso_result.get("anomaly_status") == "AVAILABLE":
                    is_anomaly = iso_result["is_anomaly"]
                    anomaly_score = iso_result["anomaly_score"]
                    anomaly_status = "AVAILABLE"
                else:
                    is_anomaly = ml_prediction_result.get("is_anomaly")
                    anomaly_score = ml_prediction_result.get("anomaly_score")
                    anomaly_status = ml_prediction_result.get("anomaly_status", "NOT_AVAILABLE")
            else:
                ml_classification_status = "FALLBACK"
                fallback_used = True
                fallback_reason = (
                    ml_prediction_result.get("fallback_reason")
                    if ml_prediction_result
                    else "ML inference skipped or failed; rule-based quality grading used."
                )
                ml_classification_reason = fallback_reason
                prediction_source = "Rule Engine"
                overall_prediction = ml_prediction_result.get("predicted_grade") if ml_prediction_result else None
                confidence_score = ml_prediction_result.get("confidence_score") if ml_prediction_result else 1.0
                champion_model = None
                anomaly_status = (ml_prediction_result or {}).get("anomaly_status", "NOT_APPLICABLE_FALLBACK_USED")
        elif models_applicability.get("random_forest", {}).get("status") == "ARTIFACT MISSING":
            ml_classification_status = "ARTIFACT MISSING"
            ml_classification_reason = models_applicability["random_forest"].get("reason")
            prediction_source = "Rule Engine"
            fallback_used = True
            fallback_reason = ml_classification_reason
        else:
            ml_classification_status = "NOT AVAILABLE"
            ml_classification_reason = models_applicability.get("random_forest", {}).get("reason", "No active classifier model artifact available")
            prediction_source = "Rule Engine"
            fallback_used = True
            fallback_reason = ml_classification_reason

        shap_status = "NOT_APPLICABLE"
        shap_failure_reason = None
        explainer_name = "Not Applicable (Deterministic EDQI)"
        top_positive_features = []
        top_negative_features = []
        raw_shap_values = {}
        normalized_shap_values = {}
        base_value = None

        if ml_classification_status == "AVAILABLE":
            if explanation_result and explanation_result.get("shap_status") == "AVAILABLE":
                shap_status = "AVAILABLE"
                explainer_name = explanation_result.get("explainer_name", "SHAP TreeExplainer")
                top_positive_features = explanation_result.get("top_positive_features", [])
                top_negative_features = explanation_result.get("top_negative_features", [])
                raw_shap_values = explanation_result.get("raw_shap_values", {})
                normalized_shap_values = explanation_result.get("normalized_shap_values", {})
                base_value = explanation_result.get("base_value")
            else:
                shap_status = "UNAVAILABLE"
                explainer_name = "SHAP Unavailable"
                shap_failure_reason = (
                    (explanation_result or {}).get("shap_failure_reason")
                    or "SHAP explanation generation failed or returned no attributions."
                )
        elif file_category == 'tabular' and domain_compatible and ml_classification_status == "FALLBACK":
            shap_status = "UNAVAILABLE"
            explainer_name = "SHAP Unavailable"
            shap_failure_reason = fallback_reason

        # Authoritative Combined Cumulative Repair Impact across ALL proposed repairs
        cumulative_repair_impact = QualityScoreCalculator.calculate_cumulative_repair_impact(
            dimensions_scores, recommendations, file_category
        )

        prob_count = len(recommendations)
        if prob_count == 0:
            factual_interpretation = f"The dataset exhibits Excellent Data Quality (Score: {overall_score:.1f}/100, Grade: {quality_grade}) with 0 quality issues identified across all applicable dimensions."
        elif overall_score >= 95.0:
            factual_interpretation = f"The dataset exhibits Excellent Data Quality (Score: {overall_score:.1f}/100, Grade: {quality_grade}) with {prob_count} actionable finding(s) identified for review."
        elif overall_score >= 90.0:
            factual_interpretation = f"The dataset exhibits High Data Quality (Score: {overall_score:.1f}/100, Grade: {quality_grade}) with {prob_count} actionable improvement(s) identified across applicable quality dimensions."
        elif overall_score >= 80.0:
            factual_interpretation = f"The dataset exhibits Good Data Quality (Score: {overall_score:.1f}/100, Grade: {quality_grade}) with {prob_count} completeness or validity defect(s) requiring review."
        else:
            factual_interpretation = f"The dataset exhibits Fair to Low Data Quality (Score: {overall_score:.1f}/100, Grade: {quality_grade}) with {prob_count} critical completeness or integrity defect(s) requiring immediate correction."

        summary_header = {
            "file_name": source_file_name,
            "file_type": file_ext.upper(),
            "file_category": file_category,
            "structural_info": structural_stats.get("label", f"File: {source_file_name}"),
            "assessment_type": "Universal Automated EDQI Engine Assessment",
            "overall_score": overall_score,
            "quality_grade": quality_grade,
            "factual_interpretation": factual_interpretation
        }

        # Atomic persistence of live assessment (reusing AB_NYC PredictionHistory/ExplainabilityReport when present)
        from django.db import transaction
        from edqi.ml_engine.models import PredictionHistory, TrainedModel
        from edqi.models import EnterpriseDataQualityReport, QualityIssue

        source_provenance_payload = {
            "source_file": source_file_name,
            "logical_path": logical_path,
            "document_id": str(doc_id) if doc_id else "N/A",
            "record_id": structural_stats.get("label", f"File: {source_file_name}"),
            "record_label": f"{file_category.upper()}: {source_file_name}",
            "department": "Enterprise Data Quality Intelligence",
        }
        diagnostic_status = "FINDINGS_AVAILABLE" if len(recommendations) > 0 else "NO_ACTIONABLE_FINDINGS"
        if diagnostic_status == "NO_ACTIONABLE_FINDINGS":
            sub_100 = [f"{k}={v}%" for k, v in dimensions_scores.items() if k != "quality_score" and isinstance(v, (int, float)) and float(v) < 100.0]
            diagnostic_summary = (
                f"All evaluated quality checks passed remediation thresholds; minor sub-100% metrics ({', '.join(sub_100)}) do not warrant corrective action."
                if sub_100
                else "All evaluated quality checks passed at 100%."
            )
        else:
            diagnostic_summary = f"{len(recommendations)} actionable diagnostic finding(s) identified."

        shadow_flag = str(request.data.get("enable_shadow", "")).lower()
        shadow_enabled = shadow_flag not in ("false", "0")
        exploratory_shadow = None
        if shadow_enabled:
            include_shap = str(request.data.get("include_shadow_shap", "")).lower() not in ("false", "0")
            shadow_bytes = file_bytes
            shadow_ext = file_ext
            if not shadow_bytes and uploaded_file is not None:
                try:
                    uploaded_file.seek(0)
                    shadow_bytes = uploaded_file.read()
                except Exception:
                    shadow_bytes = None
            if not shadow_bytes and file_category == 'tabular' and records_list:
                try:
                    import csv as _csv
                    _buf = io.StringIO()
                    _headers = records_list[0].get("headers") or list((records_list[0].get("row_dict") or {}).keys())
                    if _headers:
                        _writer = _csv.DictWriter(_buf, fieldnames=_headers)
                        _writer.writeheader()
                        for _rec in records_list:
                            _writer.writerow(_rec.get("row_dict") or {})
                        shadow_bytes = _buf.getvalue().encode("utf-8")
                        shadow_ext = "csv"
                except Exception:
                    shadow_bytes = None
            if shadow_bytes:
                exploratory_shadow = _run_shadow_safely(
                    file_bytes=shadow_bytes,
                    source_file_name=source_file_name,
                    file_ext=shadow_ext,
                    include_shap=include_shap,
                )
            shadow_bytes = None
            file_bytes = None

        _non_applicable_statuses = {
            "NOT APPLICABLE",
            "NOT_APPLICABLE",
            "NOT_APPLICABLE_DOMAIN_MISMATCH",
            "NOT TRAINED",
            "INACTIVE",
            "TRAINED",
        }
        prod_applied = sum(
            1 for v in models_applicability.values()
            if isinstance(v, dict) and v.get("status") == "APPLIED"
        )
        prod_applicable_failed = sum(
            1 for v in models_applicability.values()
            if isinstance(v, dict) and v.get("status") not in (_non_applicable_statuses | {"APPLIED"})
        )
        univ_execs = (exploratory_shadow or {}).get("model_executions") or []
        univ_applied = sum(
            1 for m in univ_execs
            if m.get("execution_status") == "COMPLETED"
        )
        univ_failed = sum(
            1 for m in univ_execs
            if m.get("execution_status") not in (_non_applicable_statuses | {"COMPLETED"})
        )
        shadow_meta = (exploratory_shadow or {}).get("metadata") or {}
        if exploratory_shadow and not univ_execs and shadow_meta.get("shadow_status") == "FAILED":
            univ_failed += 1

        total_applied = prod_applied + univ_applied
        total_applicable_failed = prod_applicable_failed + univ_failed
        iso_applied = (models_applicability.get("isolation_forest") or {}).get("status") == "APPLIED"

        if total_applied == 0 and total_applicable_failed == 0:
            overall_ml_status = "NOT_SUPPORTED"
        elif total_applied == 0 and total_applicable_failed > 0:
            overall_ml_status = "FAILED"
        elif total_applied == 1 and iso_applied and univ_applied == 0 and prod_applied == 1 and total_applicable_failed == 0:
            overall_ml_status = "ANOMALY_DETECTION_ONLY"
        elif total_applicable_failed > 0:
            overall_ml_status = "PARTIALLY_APPLIED"
        else:
            overall_ml_status = "APPLIED"

        trace_payload = {
            "dataset_assessed": source_file_name,
            "logical_path": logical_path,
            "file_category": file_category,
            "structural_stats": structural_stats,
            "source_type": source_type,
            "input_features": dimensions_scores,
            "score_traceability": score_traceability,
            "overall_score": float(overall_score),
            "quality_grade": quality_grade,
            "diagnostic_status": diagnostic_status,
            "diagnostic_summary": diagnostic_summary,
            "overall_ml_status": overall_ml_status,
            "ml_classification_status": ml_classification_status,
            "ml_classification_reason": ml_classification_reason,
            "champion_model": champion_model,
            "prediction_source": prediction_source,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "shap_status": shap_status,
            "shap_failure_reason": shap_failure_reason,
            "anomaly_status": anomaly_status,
            "is_anomaly": is_anomaly,
            "anomaly_score": anomaly_score,
            "models_applicability": models_applicability,
            "source_provenance": source_provenance_payload,
            "exploratory_shadow": exploratory_shadow,
            "model_used": champion_model or ("RULE_FALLBACK" if fallback_used else None),
            "time_ms": round((time.time() - start) * 1000.0, 2),
        }
        report_meta_payload = {
            "live_assessment": True,
            "owner_id": request.user.id if request.user and request.user.is_authenticated else None,
            "source_type": source_type,
            "document_id": str(kdoc_obj.id) if kdoc_obj else None,
            "source_file": source_file_name,
        }

        # Deterministic 1:1 KnowledgeRecord association only when document has exactly 1 record
        linked_kr = None
        if kdoc_obj is not None and kdoc_obj.records.count() == 1:
            linked_kr = kdoc_obj.records.first()

        try:
            with transaction.atomic():
                if explanation_result and explanation_result.get("report_id"):
                    persisted_report = ExplainabilityReport.objects.select_related("prediction").get(
                        report_id=explanation_result["report_id"]
                    )
                    persisted_pred = persisted_report.prediction
                    if linked_kr is not None and persisted_pred.knowledge_record_id is None:
                        persisted_pred.knowledge_record = linked_kr
                        persisted_pred.save(update_fields=["knowledge_record"])
                    persisted_report.recommendations = recommendations[:15]
                    persisted_report.summary = factual_interpretation
                    persisted_report.processing_trace = trace_payload
                    persisted_report.metadata = report_meta_payload
                    persisted_report.save(update_fields=["recommendations", "summary", "processing_trace", "metadata"])
                else:
                    pred_grade_val = overall_prediction if overall_prediction else "NOT_APPLICABLE"
                    prob_val = (
                        ml_prediction_result.get("predicted_probability")
                        if ml_prediction_result and ml_prediction_result.get("predicted_probability")
                        else {}
                    )
                    persisted_pred = PredictionHistory.objects.create(
                        knowledge_record=linked_kr,
                        predicted_grade=pred_grade_val,
                        predicted_probability=prob_val,
                        is_anomaly=bool(is_anomaly) if is_anomaly is not None else False,
                        anomaly_score=float(anomaly_score) if anomaly_score is not None else 0.0,
                        model_name=champion_model or ("RULE_FALLBACK" if fallback_used else "EDQI_DETERMINISTIC"),
                        algorithm=prediction_source or "Rule Engine",
                        model_version="1.0.0",
                        dataset_version=file_category,
                        prediction_source=prediction_source or "Rule Engine",
                        prediction_time_ms=trace_payload["time_ms"],
                        confidence_level="VERY_HIGH",
                        execution_trace={
                            "input_features": dimensions_scores,
                            "anomaly_status": anomaly_status,
                            "document_id": str(kdoc_obj.id) if kdoc_obj else None,
                        },
                    )
                    model_obj, _ = TrainedModel.objects.get_or_create(
                        model_name="Rule_Engine_Fallback",
                        defaults={
                            "version": "1.0.0",
                            "algorithm": "Rule-Based Fallback",
                            "dataset_version": "1.0",
                            "status": "RETIRED",
                            "model_health": "HEALTHY",
                            "model_path": "",
                            "pipeline_path": "",
                            "supports_explainability": False,
                        },
                    )
                    persisted_report = ExplainabilityReport.objects.create(
                        prediction=persisted_pred,
                        trained_model=model_obj,
                        overall_prediction=pred_grade_val,
                        confidence_score=float(confidence_score) if confidence_score is not None else 1.0,
                        base_value=float(base_value) if base_value is not None else 0.0,
                        predicted_probability=prob_val,
                        top_positive_features=top_positive_features,
                        top_negative_features=top_negative_features,
                        raw_shap_values=raw_shap_values,
                        normalized_shap_values=normalized_shap_values,
                        recommendations=recommendations[:15],
                        summary=factual_interpretation,
                        explainer_name=explainer_name,
                        explainer_version="1.0" if shap_status == "AVAILABLE" else "N/A",
                        model_algorithm=model_obj.algorithm,
                        model_version=model_obj.version,
                        dataset_version=file_category,
                        feature_version="1.0",
                        processing_trace=trace_payload,
                        metadata=report_meta_payload,
                    )

                if linked_kr is not None:
                    q_rep = EnterpriseDataQualityReport.objects.create(
                        knowledge_record=linked_kr,
                        overall_quality_score=float(overall_score),
                        quality_grade=quality_grade,
                        completeness_score=float(dimensions_scores.get("completeness_score", dimensions_scores.get("completeness", dimensions_scores.get("text_completeness", 100.0)))),
                        validity_score=float(dimensions_scores.get("validity_score", dimensions_scores.get("validity", dimensions_scores.get("schema_validity", 100.0)))),
                        consistency_score=float(dimensions_scores.get("consistency_score", dimensions_scores.get("consistency", dimensions_scores.get("structure_consistency", 100.0)))),
                        uniqueness_score=float(dimensions_scores.get("uniqueness_score", dimensions_scores.get("uniqueness", dimensions_scores.get("key_uniqueness", 100.0)))),
                        timeliness_score=float(dimensions_scores.get("timeliness_score", dimensions_scores.get("timeliness", 100.0))),
                        assessment_status="COMPLETED",
                        processing_trace={
                            "live_assessment": True,
                            "file_category": file_category,
                            "score_traceability": score_traceability,
                        },
                    )
                    for rec_item in recommendations[:15]:
                        QualityIssue.objects.create(
                            report=q_rep,
                            field_name=str(rec_item.get("field_name") or "Dataset")[:255],
                            issue_type=str(rec_item.get("category") or "QUALITY_ISSUE").upper().replace(" ", "_")[:100],
                            severity=str(rec_item.get("priority") or "MEDIUM")[:50],
                            expected_value=str(rec_item.get("expected_value") or "Valid value")[:255],
                            actual_value=str(rec_item.get("current_value") or "N/A")[:255],
                            description=str(rec_item.get("recommendation") or ""),
                            suggested_fix=str(rec_item.get("recommendation") or ""),
                            recommendation_confidence=float(rec_item.get("recommendation_confidence") or 90.0),
                        )
        except Exception as persist_err:
            ExplainabilityLogger.exception("Failed to persist live assessment", persist_err)
            return Response(
                {"error": f"Failed to persist assessment: {str(persist_err)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        report_payload = {
            "report_id": str(persisted_report.report_id),
            "prediction_id": str(persisted_pred.prediction_id),
            "overall_prediction": overall_prediction,
            "confidence_score": confidence_score,
            "overall_ml_status": overall_ml_status,
            "overall_score": overall_score,
            "quality_grade": quality_grade,
            "diagnostic_status": diagnostic_status,
            "diagnostic_summary": diagnostic_summary,
            "score_traceability": score_traceability,
            "cumulative_repair_impact": cumulative_repair_impact,
            "summary_header": summary_header,
            "ml_classification_status": ml_classification_status,
            "ml_classification_reason": ml_classification_reason,
            "champion_model": champion_model,
            "prediction_source": prediction_source,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "file_category": file_category,
            "file_extension": file_ext,
            "is_anomaly": is_anomaly,
            "anomaly_score": anomaly_score,
            "anomaly_status": anomaly_status,
            "models_applicability": models_applicability,
            "shap_status": shap_status,
            "shap_failure_reason": shap_failure_reason,
            "explainer_name": explainer_name,
            "base_value": base_value,
            "top_positive_features": top_positive_features,
            "top_negative_features": top_negative_features,
            "raw_shap_values": raw_shap_values,
            "normalized_shap_values": normalized_shap_values,
            "source_provenance": source_provenance_payload,
            "structural_stats": structural_stats,
            "input_features": dimensions_scores,
            "recommendations": recommendations[:15],
            "processing_trace": trace_payload,
            "created_at": persisted_report.created_at.isoformat() if persisted_report.created_at else datetime.now().isoformat(),
        }
        if exploratory_shadow is not None:
            report_payload["exploratory_shadow"] = exploratory_shadow

        return Response(report_payload, status=status.HTTP_200_OK)


_shadow_service = None


def _get_shadow_service():
    global _shadow_service
    if _shadow_service is None:
        from edqi.feature_engineering.universal.shadow_service import ShadowAssessmentService
        _shadow_service = ShadowAssessmentService()
    return _shadow_service


def _run_shadow_safely(file_bytes, source_file_name: str, file_ext: str, include_shap: bool = False, assessment_id: str = None):
    import tempfile
    tmp_path = None
    stage = "validation"
    try:
        if not file_bytes:
            logger.warning("Exploratory shadow skipped for %s (%s): no raw file bytes", source_file_name, stage)
            return {
                "metadata": {
                    "assessment_id": assessment_id,
                    "source_file": source_file_name,
                    "shadow_status": "FAILED",
                    "execution_stage": stage,
                    "reason": "No raw file bytes available for exploratory extraction",
                },
                "data_quality_prediction": None,
                "extraction_quality_prediction": None,
                "shap_explanation": None,
            }
        stage = "temp_file_write"
        suffix = f".{file_ext.lstrip('.')}" if file_ext else os.path.splitext(source_file_name)[1]
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(file_bytes)
            tmp_path = tmp.name
        stage = "shadow_execution"
        return _get_shadow_service().assess(
            tmp_path,
            source_file_name=source_file_name,
            explicit_format=file_ext.lstrip('.').upper() if file_ext else None,
            enabled=True,
            include_shap=include_shap,
            assessment_id=assessment_id,
        )
    except Exception as exc:
        logger.exception("Exploratory shadow assessment failed at stage=%s for %s", stage, source_file_name)
        ExplainabilityLogger.exception(f"Exploratory shadow assessment failed at stage={stage} for {source_file_name}", exc)
        return {
            "metadata": {
                "assessment_id": assessment_id,
                "source_file": source_file_name,
                "shadow_status": "FAILED",
                "execution_stage": stage,
                "reason": "Exploratory shadow assessment failed",
            },
            "data_quality_prediction": None,
            "extraction_quality_prediction": None,
            "shap_explanation": None,
        }
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


class ExploratoryShadowAssessView(APIView):
    """
    POST /api/v1/edqi/exploratory-shadow/
    Isolated exploratory ML + on-demand SHAP endpoint (never modifies deterministic EDQI).
    """
    def post(self, request):
        uploaded_file = request.FILES.get("file")
        if not uploaded_file:
            return Response({"error": "File upload is required"}, status=status.HTTP_400_BAD_REQUEST)
        include_shap = str(request.data.get("include_shap", "")).lower() in ("true", "1")
        file_bytes = uploaded_file.read()
        ext = os.path.splitext(uploaded_file.name)[1].lower().strip(".")
        result = _run_shadow_safely(
            file_bytes=file_bytes,
            source_file_name=uploaded_file.name,
            file_ext=ext,
            include_shap=include_shap,
        )
        return Response(result, status=status.HTTP_200_OK)



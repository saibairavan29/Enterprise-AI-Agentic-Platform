from edqi.explainability.models import ExplainabilityReport

class ExplainabilityRepository:
    """
    Data access repository managing database operations for ExplainabilityReport models.
    """
    def save_report(self, report: ExplainabilityReport) -> ExplainabilityReport:
        """
        Saves or updates an ExplainabilityReport.
        """
        report.save()
        return report

    def get_report_by_id(self, report_id) -> ExplainabilityReport:
        """
        Retrieves a report by its UUID primary key with prefetched provenance.
        """
        return (
            ExplainabilityReport.objects.select_related(
                "prediction__knowledge_record__knowledge_document__source_document",
                "prediction__knowledge_record__knowledge_document__folder",
            )
            .filter(report_id=report_id)
            .first()
        )

    def get_report_by_prediction(self, prediction_id) -> ExplainabilityReport:
        """
        Retrieves the report associated with a PredictionHistory record (by UUID
        prediction_id or integer PK) with prefetched provenance.
        """
        import uuid as _uuid
        qs = ExplainabilityReport.objects.select_related(
            "prediction__knowledge_record__knowledge_document__source_document",
            "prediction__knowledge_record__knowledge_document__folder",
        )
        if isinstance(prediction_id, int) and not isinstance(prediction_id, bool):
            return qs.filter(prediction_id=prediction_id).first()
        s_val = str(prediction_id).strip()
        if s_val.isdigit():
            return qs.filter(prediction_id=int(s_val)).first()
        try:
            u_val = _uuid.UUID(s_val)
            return qs.filter(prediction__prediction_id=u_val).first()
        except (ValueError, TypeError):
            return None

    def list_reports(self, page: int = 1, page_size: int = 25, user=None) -> dict:
        """
        Returns a paginated dict of lightweight explanation report summaries using
        ORM .values() projection and a single batch lookup for authoritative
        EnterpriseDataQualityReport scores/grades (no N+1 queries), enforcing
        Personal vs Team repository isolation when user is provided.
        """
        from django.db.models import Q
        from edqi.models import EnterpriseDataQualityReport

        qs = ExplainabilityReport.objects.order_by('-created_at')
        if user is not None and not getattr(user, "is_superuser", False):
            # Allow:
            # 1) Team-scoped KnowledgeDocuments (not personal folder/path/metadata)
            # 2) Personal KnowledgeDocuments owned by user
            # 3) Local/document-level reports owned by user (metadata__owner_id == user.id)
            # 4) Legacy reports without KnowledgeRecord and without personal/local owner restriction
            team_doc_q = (
                Q(prediction__knowledge_record__knowledge_document__isnull=False)
                & (
                    Q(prediction__knowledge_record__knowledge_document__folder__isnull=True)
                    | ~Q(prediction__knowledge_record__knowledge_document__folder__repository_type="personal")
                )
                & ~Q(prediction__knowledge_record__knowledge_document__logical_path__istartswith="personal/")
                & ~Q(prediction__knowledge_record__knowledge_document__metadata__contains={"repository_type": "personal"})
            )
            team_meta_q = Q(metadata__source_type="team")
            own_doc_q = (
                Q(prediction__knowledge_record__knowledge_document__owner_id=user.id)
                | Q(prediction__knowledge_record__knowledge_document__folder__owner_id=user.id)
            )
            own_live_q = Q(metadata__owner_id=user.id)
            legacy_unlinked_q = Q(prediction__knowledge_record__isnull=True) & ~Q(metadata__has_key="owner_id")
            qs = qs.filter(team_doc_q | team_meta_q | own_doc_q | own_live_q | legacy_unlinked_q)

        total_count = qs.count()
        offset = (page - 1) * page_size
        rows = list(
            qs.values(
                "report_id",
                "prediction_id",
                "overall_prediction",
                "confidence_score",
                "model_version",
                "explainer_name",
                "raw_shap_values",
                "processing_trace",
                "metadata",
                "created_at",
                "prediction__model_name",
                "prediction__prediction_source",
                "prediction__knowledge_record_id",
                "prediction__knowledge_record__knowledge_document__title",
                "prediction__knowledge_record__knowledge_document__source_document__original_name",
            )[offset : offset + page_size]
        )

        kr_ids = [r["prediction__knowledge_record_id"] for r in rows if r.get("prediction__knowledge_record_id") is not None]
        latest_by_kr = {}
        if kr_ids:
            q_reps = (
                EnterpriseDataQualityReport.objects.filter(knowledge_record_id__in=kr_ids)
                .order_by("knowledge_record_id", "-created_at")
                .values("knowledge_record_id", "overall_quality_score", "quality_grade")
            )
            for qr in q_reps:
                kr_id = qr["knowledge_record_id"]
                if kr_id not in latest_by_kr:
                    latest_by_kr[kr_id] = qr

        import os
        for r in rows:
            trace = r.get("processing_trace") or {}
            meta = r.get("metadata") or {}
            if trace.get("overall_score") is not None and trace.get("quality_grade"):
                r["overall_score"] = float(trace["overall_score"])
                r["quality_grade"] = trace["quality_grade"]
            else:
                qr = latest_by_kr.get(r.get("prediction__knowledge_record_id"))
                r["overall_score"] = float(qr["overall_quality_score"]) if qr and qr.get("overall_quality_score") is not None else None
                r["quality_grade"] = qr["quality_grade"] if qr else None
            if not r.get("prediction__knowledge_record__knowledge_document__title") and meta.get("source_file"):
                r["prediction__knowledge_record__knowledge_document__title"] = meta.get("source_file")

            # Derive conservative ML and SHAP status without fabricating availability
            orig_name = r.get("prediction__knowledge_record__knowledge_document__source_document__original_name")
            doc_title = r.get("prediction__knowledge_record__knowledge_document__title")
            src_name = orig_name or doc_title or ""
            ext = os.path.splitext(src_name)[1].lower().strip(".")
            is_non_tabular_ext = ext in {"docx", "doc", "txt", "md", "pdf", "png", "jpg", "jpeg", "tiff", "bmp", "webp"}

            raw_shap = r.pop("raw_shap_values", None) or {}
            expl_name = r.get("explainer_name") or ""
            ml_status = trace.get("ml_classification_status")
            shap_status = trace.get("shap_status")
            shadow = trace.get("exploratory_shadow") if isinstance(trace.get("exploratory_shadow"), dict) else None

            shadow_shap_available = False
            shadow_shap_failed = False
            if shadow:
                sh_list = shadow.get("shap_explanations") or []
                sh_one = shadow.get("shap_explanation") or {}
                if any(isinstance(s, dict) and s.get("explanation_status") == "AVAILABLE" for s in sh_list) or sh_one.get("explanation_status") == "AVAILABLE":
                    shadow_shap_available = True
                elif sh_one.get("explanation_status") in {"UNAVAILABLE", "FAILED"}:
                    shadow_shap_failed = True

            if shap_status in {"AVAILABLE", "UNAVAILABLE", "NOT_APPLICABLE"}:
                pass
            elif len(raw_shap) > 0 and expl_name == "SHAP TreeExplainer":
                shap_status = "AVAILABLE"
            elif is_non_tabular_ext or ml_status in {"NOT_APPLICABLE", "NOT APPLICABLE", "NOT_APPLICABLE_DOMAIN_MISMATCH"}:
                shap_status = "NOT_APPLICABLE"
            elif trace.get("fallback_used") is True:
                shap_status = "UNAVAILABLE"
            else:
                shap_status = "UNKNOWN_LEGACY"

            if not ml_status:
                if is_non_tabular_ext:
                    ml_status = "NOT_APPLICABLE"
                elif r.get("prediction__model_name") == "RULE_FALLBACK" or trace.get("fallback_used") is True:
                    ml_status = "FALLBACK"
                elif len(raw_shap) > 0 and expl_name == "SHAP TreeExplainer":
                    ml_status = "AVAILABLE"
                else:
                    ml_status = "UNKNOWN_LEGACY"

            if ml_status == "NOT APPLICABLE":
                ml_status = "NOT_APPLICABLE"

            r["ml_classification_status"] = ml_status
            r["shap_status"] = shap_status
            r["prediction_source"] = trace.get("prediction_source") or r.get("prediction__prediction_source") or "Rule Engine"
            r["fallback_used"] = bool(trace.get("fallback_used", r.get("prediction__model_name") == "RULE_FALLBACK"))
            if ml_status in {"NOT_APPLICABLE", "NOT_APPLICABLE_DOMAIN_MISMATCH"}:
                r["overall_prediction"] = None

            if shadow_shap_available and (not expl_name or expl_name == "None (SHAP Unavailable)"):
                r["explainer_name"] = "SHAP TreeExplainer (Universal)"

            r["overall_ml_status"] = trace.get("overall_ml_status")
            r["anomaly_status"] = trace.get("anomaly_status")
            r["is_anomaly"] = trace.get("is_anomaly")
            r["anomaly_score"] = trace.get("anomaly_score")
            if shadow:
                r["exploratory_shadow"] = {
                    "metadata": shadow.get("metadata"),
                    "data_quality_prediction": shadow.get("data_quality_prediction"),
                    "extraction_quality_prediction": shadow.get("extraction_quality_prediction"),
                    "model_executions": [
                        {
                            "model_key": m.get("model_key"),
                            "model_name": m.get("model_name"),
                            "model_version": m.get("model_version"),
                            "execution_status": m.get("execution_status"),
                            "predicted_class": m.get("predicted_class"),
                            "confidence": m.get("confidence"),
                        }
                        for m in (shadow.get("model_executions") or [])
                        if isinstance(m, dict)
                    ],
                    "shap_status": "AVAILABLE" if shadow_shap_available else ("UNAVAILABLE" if shadow_shap_failed else (shadow.get("shap_explanation") or {}).get("explanation_status")),
                }
            else:
                r["exploratory_shadow"] = None

        return {
            "count": total_count,
            "rows": rows,
        }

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
        Retrieves the report associated with a PredictionHistory record with prefetched provenance.
        """
        return (
            ExplainabilityReport.objects.select_related(
                "prediction__knowledge_record__knowledge_document__source_document",
                "prediction__knowledge_record__knowledge_document__folder",
            )
            .filter(prediction_id=prediction_id)
            .first()
        )

    def list_reports(self, page: int = 1, page_size: int = 25) -> dict:
        """
        Returns a paginated dict of lightweight explanation report summaries using
        ORM .values() projection to avoid fetching large text/JSON blobs.
        """
        qs = ExplainabilityReport.objects.order_by('-created_at')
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
                "created_at",
                "prediction__knowledge_record__knowledge_document__title",
                "prediction__knowledge_record__knowledge_document__source_document__original_name",
            )[offset : offset + page_size]
        )
        return {
            "count": total_count,
            "rows": rows,
        }

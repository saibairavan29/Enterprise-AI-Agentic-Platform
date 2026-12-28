import time
import logging
import uuid
from edqi.models import EnterpriseDatasetProfile, EnterpriseQualityMetrics
from edqi.profilers.data_profiler import DataProfiler
from edqi.services.assessment_service import EnterpriseQualityAssessmentService, AssessmentContext
from edqi.builders.statistics_builder import StatisticsBuilder
from edqi.repositories.quality_repository import QualityRepository
from edqi.repositories.profile_repository import ProfileRepository
from edqi.repositories.metrics_repository import MetricsRepository
from repository.models import KnowledgeDocument, KnowledgeRecord

logger = logging.getLogger(__name__)

class BatchAssessmentService:
    """
    Service executing batch-level data quality profiling, single record assessments,
    and aggregate metrics calculations.
    """
    def __init__(self):
        self.quality_repo = QualityRepository()
        self.profile_repo = ProfileRepository()
        self.metrics_repo = MetricsRepository()
        self.profiler = DataProfiler()
        self.assessment_service = EnterpriseQualityAssessmentService()

    def assess_document_records(self, document_id: int, pipeline_id: str = None, user_id: int = None) -> EnterpriseQualityMetrics:
        """
        Orchestrates profiling and quality assessments for all records belonging to a document.
        """
        logger.info(f"Starting batch quality assessment for document {document_id}")
        start_time = time.time()
        
        batch_id = f"batch-{uuid.uuid4()}"
        if not pipeline_id:
            pipeline_id = f"pipe-{uuid.uuid4()}"

        # 1. Retrieve records and document
        doc = KnowledgeDocument.objects.filter(pk=document_id).first()
        if not doc:
            raise ValueError(f"KnowledgeDocument {document_id} was not found.")

        records_qs = KnowledgeRecord.objects.filter(knowledge_document_id=document_id).order_by('id')
        total_records = records_qs.count()

        # 2. If empty, atomically replace metrics/profile and return
        if total_records == 0:
            logger.warning(f"No records found to assess for document {document_id}")
            from django.db import transaction
            with transaction.atomic():
                self.metrics_repo.delete_metrics_for_document(document_id)
                self.profile_repo.delete_profiles_for_document(document_id)
                metrics = EnterpriseQualityMetrics(
                    knowledge_document=doc,
                    batch_id=batch_id,
                    record_count=0
                )
                return self.metrics_repo.save_metrics(metrics)

        # 3. Streaming duplicate detection + bounded profiling (never holds full-repo list past profiling)
        import collections
        import hashlib
        import json
        emp_ids_counter = collections.Counter()
        emails_counter = collections.Counter()
        profile_sample = []
        profile_sample_limit = 2000

        profiling_start = time.time()
        for cdata in records_qs.values_list('canonical_data', flat=True).iterator(chunk_size=500):
            if not cdata:
                continue
            if len(profile_sample) < profile_sample_limit:
                profile_sample.append(cdata)
            for f, val in cdata.items():
                fl = f.lower()
                if "employee_id" in fl or "emp_id" in fl:
                    if val is not None:
                        emp_ids_counter[str(val).strip()] += 1
                elif "email" in fl and val:
                    emails_counter[str(val).strip().lower()] += 1

        doc_stats, field_profs = self.profiler.profile_records(profile_sample)
        doc_stats["total_records"] = total_records
        profiling_time_ms = (time.time() - profiling_start) * 1000.0
        profile_sample.clear()

        duplicate_employee_ids = {k for k, v in emp_ids_counter.items() if v > 1}
        duplicate_emails = {k for k, v in emails_counter.items() if v > 1}
        emp_ids_counter.clear()
        emails_counter.clear()

        # Delay profile persistence until assessment succeeds so failed runs preserve previous valid profile
        dataset_profile = EnterpriseDatasetProfile(
            knowledge_document=doc,
            document_statistics=doc_stats,
            field_profiles=field_profs
        )

        # 5. Build context container with reliable file_category from source_document metadata
        import os
        source_name = None
        if doc.source_document:
            source_name = doc.source_document.original_name or (
                os.path.basename(doc.source_document.file.name) if doc.source_document.file else None
            )
        if not source_name:
            source_name = doc.title or ""
        ext = os.path.splitext(source_name)[1].lower().strip(".")
        if ext in {"csv", "xlsx", "xls", "tsv"}:
            file_category = "tabular"
        elif ext == "json":
            file_category = "json"
        elif ext == "pdf":
            file_category = "pdf"
        elif ext in {"docx", "doc", "txt", "md", "markdown", "log"}:
            file_category = "text_doc"
        elif ext in {"png", "jpg", "jpeg", "tiff", "bmp", "webp", "gif"}:
            file_category = "image"
        else:
            file_category = None

        dataset_columns = set()
        for k in field_profs.keys():
            dataset_columns.add(k)

        context = AssessmentContext(
            pipeline_id=pipeline_id,
            document_id=document_id,
            batch_id=batch_id,
            user_id=user_id
        )
        # Attach sets to context dynamically
        context.duplicate_employee_ids = duplicate_employee_ids
        context.duplicate_emails = duplicate_emails
        context.profiling_time_ms = profiling_time_ms
        context.file_category = file_category
        context.dataset_columns = dataset_columns

        # 6. Run incremental assessment loop (reuse unchanged record reports, track failures explicitly)
        reports = []
        batch_issues = []
        reused_records = 0
        reassessed_records = 0
        failed_records = 0
        succeeded_records = 0

        from edqi.models import EnterpriseDataQualityReport
        existing_reports_by_rec = {}
        for rep in (
            EnterpriseDataQualityReport.objects.filter(knowledge_record__knowledge_document_id=document_id)
            .prefetch_related('issues')
            .order_by('-updated_at')
        ):
            if rep.knowledge_record_id not in existing_reports_by_rec:
                existing_reports_by_rec[rep.knowledge_record_id] = rep

        from edqi.ml_engine.services.prediction_service import PredictionService
        from edqi.explainability.explanation_service import ExplanationService
        pred_service = PredictionService()
        explain_service = ExplanationService()

        from django.db import connections, close_old_connections, transaction
        in_atomic = any(conn.in_atomic_block for conn in connections.all())
        for idx, rec in enumerate(records_qs.iterator(chunk_size=200)):
            if idx > 0 and idx % 10 == 0 and not in_atomic:
                close_old_connections()
                time.sleep(0.005)
            try:
                # Fingerprint reflects actual assessment inputs (not doc.current_version alone)
                fp_payload = json.dumps(
                    {
                        "c": rec.canonical_data or {},
                        "a": rec.additional_fields or {},
                        "dup_e": sorted(duplicate_employee_ids) if duplicate_employee_ids else [],
                        "dup_m": sorted(duplicate_emails) if duplicate_emails else [],
                    },
                    sort_keys=True,
                    default=str,
                )
                rec_fp = hashlib.sha256(fp_payload.encode("utf-8")).hexdigest()
                existing_rep = existing_reports_by_rec.get(rec.id)
                if (
                    existing_rep is not None
                    and isinstance(existing_rep.metadata, dict)
                    and existing_rep.metadata.get("record_fingerprint") == rec_fp
                    and existing_rep.assessment_status == "COMPLETED"
                ):
                    reports.append(existing_rep)
                    batch_issues.extend(list(existing_rep.issues.all()))
                    reused_records += 1
                    succeeded_records += 1
                    continue

                if existing_rep is not None:
                    self.quality_repo.delete_reports_for_records([rec.id])

                report, issues = self.assessment_service.assess_record(rec, context)
                rep_meta = dict(report.metadata or {})
                rep_meta["record_fingerprint"] = rec_fp
                report.metadata = rep_meta
                report.save(update_fields=["metadata"])

                reports.append(report)
                batch_issues.extend(issues)
                reassessed_records += 1
                succeeded_records += 1

                # Compile ML/XAI for initial 100 records AND any modified/reassessed record beyond position 100
                if idx < 100 or existing_rep is not None:
                    try:
                        ml_feats = report.ml_ready_features
                        pred_service.predict_record_quality(rec.id, ml_feats)

                        from edqi.ml_engine.models import PredictionHistory
                        pred_record = PredictionHistory.objects.filter(knowledge_record=rec).order_by('-created_at').first()

                        if pred_record and pred_record.prediction_id:
                            explain_service.get_explanation_for_prediction(str(pred_record.prediction_id))
                    except Exception as ex:
                        logger.error(f"ML/XAI generation failed for record {rec.id}: {str(ex)}", exc_info=True)

            except Exception as e:
                failed_records += 1
                logger.error(f"Failed to assess record {rec.id}: {str(e)}", exc_info=True)

        if failed_records > 0 and succeeded_records == 0:
            raise RuntimeError(
                f"Batch assessment failed for all {failed_records} records of document {document_id}; "
                "preserving previous valid metrics and profile."
            )

        assessment_status = "COMPLETE" if failed_records == 0 else "PARTIAL"

        # 7. Compile batch metrics stats
        stats = StatisticsBuilder.compile_statistics(reports, batch_issues)

        # Add execution statistics details
        execution_stats = {
            "total_duration_sec": round(time.time() - start_time, 4),
            "assessment_status": assessment_status,
            "total_records": total_records,
            "records_processed": succeeded_records,
            "succeeded_records": succeeded_records,
            "reused_records": reused_records,
            "reassessed_records": reassessed_records,
            "failed_records": failed_records,
            "issues_count": len(batch_issues),
        }

        # Atomically persist metrics/profile; preserve previous COMPLETE metrics when assessment_status == PARTIAL
        with transaction.atomic():
            if assessment_status == "COMPLETE":
                self.profile_repo.delete_profiles_for_document(document_id)
                self.profile_repo.save_profile(dataset_profile)
                self.metrics_repo.delete_metrics_for_document(document_id)
            metrics = EnterpriseQualityMetrics(
                knowledge_document=doc,
                batch_id=batch_id,
                record_count=stats["record_count"],
                valid_count=stats["valid_count"],
                invalid_count=stats["invalid_count"],
                duplicate_count=stats["duplicate_count"],
                missing_count=stats["missing_count"],
                excellent_count=stats["excellent_count"],
                good_count=stats["good_count"],
                average_count=stats["average_count"],
                poor_count=stats["poor_count"],
                average_score=stats["average_score"],
                median_score=stats["median_score"],
                min_score=stats["min_score"],
                max_score=stats["max_score"],
                standard_deviation=stats["standard_deviation"],
                grade_distribution=stats["grade_distribution"],
                issue_distribution=stats["issue_distribution"],
                execution_statistics=execution_stats,
                dataset_version=f"v{doc.current_version}.0.0"
            )
            self.metrics_repo.save_metrics(metrics)

        logger.info(
            f"Completed batch assessment ({assessment_status}) for document {document_id}. "
            f"Average score: {metrics.average_score} | succeeded={succeeded_records}, failed={failed_records}"
        )
        return metrics

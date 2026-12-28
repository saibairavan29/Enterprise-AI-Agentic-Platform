from django.test import TestCase
from django.db import transaction
from repository.models import KnowledgeDocument, KnowledgeRecord
from edqi.models import EnterpriseDataQualityReport, EnterpriseDatasetProfile, EnterpriseQualityMetrics
from edqi.services.assessment_service import EnterpriseQualityAssessmentService, AssessmentContext
from edqi.services.batch_service import BatchAssessmentService
from repository.signals import repository_sync_completed

class AssessmentServicesTestCase(TestCase):
    def setUp(self):
        # Create a document
        self.doc = KnowledgeDocument.objects.create(
            title="HR Ingestion Sheet",
            repository_status="ACTIVE",
            record_count=2
        )
        
        import datetime
        today_str = datetime.date.today().strftime("%Y-%m-%d")

        # Create record 1: clean
        self.rec1 = KnowledgeRecord.objects.create(
            knowledge_document=self.doc,
            entity_type="employee",
            canonical_data={
                "employee_id": "EMP001",
                "email": "alice@company.com",
                "department": "HR",
                "salary": 6500.0,
                "joining_date": today_str
            }
        )
        
        # Create record 2: dirty (missing department, negative salary)
        self.rec2 = KnowledgeRecord.objects.create(
            knowledge_document=self.doc,
            entity_type="employee",
            canonical_data={
                "employee_id": "EMP002",
                "email": "invalid-bob",
                "department": "",
                "salary": -100.0,
                "joining_date": today_str
            }
        )

    def test_single_record_assessment(self):
        service = EnterpriseQualityAssessmentService()
        context = AssessmentContext(
            pipeline_id="test-pipe-123",
            document_id=self.doc.id
        )
        
        # Assess clean record
        report1, issues1 = service.assess_record(self.rec1, context)
        self.assertEqual(report1.overall_quality_score, 100.0)
        self.assertEqual(report1.quality_grade, "A+")
        self.assertEqual(len(issues1), 0)
        
        # Assess dirty record
        report2, issues2 = service.assess_record(self.rec2, context)
        self.assertTrue(report2.overall_quality_score < 100.0)
        self.assertTrue(len(issues2) > 0)
        # Verify feature vector formats (target quality_score intentionally excluded to prevent leakage)
        self.assertIn("missing_fields", report2.quality_features)
        self.assertNotIn("quality_score", report2.ml_ready_features)
        self.assertIn("feature_names", report2.ml_ready_features)

    def test_batch_assessment_service(self):
        batch_service = BatchAssessmentService()
        metrics = batch_service.assess_document_records(
            document_id=self.doc.id,
            pipeline_id="batch-pipe-456"
        )
        
        self.assertEqual(metrics.record_count, 2)
        # Average score should be the average of report1 (100) and report2 (<100)
        self.assertTrue(metrics.average_score < 100.0)
        self.assertEqual(metrics.knowledge_document, self.doc)

        # Verify dataset profile was successfully created
        profile = EnterpriseDatasetProfile.objects.filter(knowledge_document=self.doc).first()
        self.assertIsNotNone(profile)
        self.assertEqual(profile.document_statistics["total_records"], 2)

    def test_signal_event_handler(self):
        # Trigger event handler by sending signal
        # Since apps.py imports event_handler in ready(), signal should execute automatically.
        # We check that it creates metrics in the database.
        
        # Clear metrics created in setup/batch tests first
        EnterpriseQualityMetrics.objects.all().delete()
        
        repository_sync_completed.send(
            sender=self.__class__,
            document_id=self.doc.id,
            pipeline_id="signal-pipe-789",
            records_count=2
        )
        
        # Check if the metrics were saved
        metrics = EnterpriseQualityMetrics.objects.filter(knowledge_document=self.doc).first()
        self.assertIsNotNone(metrics)

    def test_incremental_batch_assessment_reuses_unchanged_and_reassesses_modified(self):
        batch_service = BatchAssessmentService()
        m1 = batch_service.assess_document_records(document_id=self.doc.id, pipeline_id="inc-1")
        self.assertEqual(m1.execution_statistics.get("reassessed_records"), 2)
        self.assertEqual(m1.execution_statistics.get("reused_records"), 0)

        # Second run with unchanged records should reuse both persisted reports
        m2 = batch_service.assess_document_records(document_id=self.doc.id, pipeline_id="inc-2")
        self.assertEqual(m2.execution_statistics.get("reused_records"), 2)
        self.assertEqual(m2.execution_statistics.get("reassessed_records"), 0)
        self.assertEqual(m2.average_score, m1.average_score)

        # Modify one record -> only 1 record reassessed, 1 reused
        self.rec1.canonical_data = {"employee_id": "EMP001", "salary": -500.0}
        self.rec1.save()
        m3 = batch_service.assess_document_records(document_id=self.doc.id, pipeline_id="inc-3")
        self.assertEqual(m3.execution_statistics.get("reused_records"), 1)
        self.assertEqual(m3.execution_statistics.get("reassessed_records"), 1)
        self.assertEqual(m3.record_count, 2)

    def test_doc_version_bump_does_not_force_reassessment(self):
        batch_service = BatchAssessmentService()
        m1 = batch_service.assess_document_records(document_id=self.doc.id, pipeline_id="ver-1")
        self.assertEqual(m1.execution_statistics.get("reassessed_records"), 2)

        self.doc.current_version += 1
        self.doc.save(update_fields=["current_version"])
        m2 = batch_service.assess_document_records(document_id=self.doc.id, pipeline_id="ver-2")
        self.assertEqual(m2.execution_statistics.get("reused_records"), 2)
        self.assertEqual(m2.execution_statistics.get("reassessed_records"), 0)

    def test_record_failure_preserves_previous_metrics_and_reports_partial(self):
        from unittest.mock import patch
        batch_service = BatchAssessmentService()
        m_valid = batch_service.assess_document_records(document_id=self.doc.id, pipeline_id="valid-1")
        valid_avg = m_valid.average_score

        # Force 1 failure and 1 success -> PARTIAL status
        self.rec1.canonical_data = {"employee_id": "EMP001", "salary": 65000.0}
        self.rec1.save()
        self.rec2.canonical_data = {"employee_id": "EMP002", "salary": 75000.0}
        self.rec2.save()
        orig_assess = batch_service.assessment_service.assess_record
        calls = {"n": 0}

        def flaky_assess(record, context, **kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise RuntimeError("simulated record failure")
            return orig_assess(record, context, **kwargs)

        with patch.object(batch_service.assessment_service, "assess_record", side_effect=flaky_assess):
            m_partial = batch_service.assess_document_records(document_id=self.doc.id, pipeline_id="partial-1")
        self.assertEqual(m_partial.execution_statistics.get("assessment_status"), "PARTIAL")
        self.assertEqual(m_partial.execution_statistics.get("failed_records"), 1)
        self.assertEqual(m_partial.execution_statistics.get("succeeded_records"), 1)

        # Force all records to fail -> raises RuntimeError and preserves prior metrics
        self.rec1.canonical_data = {"employee_id": "EMP001", "salary": 85000.0}
        self.rec1.save()
        with patch.object(batch_service.assessment_service, "assess_record", side_effect=RuntimeError("total failure")):
            with self.assertRaises(RuntimeError):
                batch_service.assess_document_records(document_id=self.doc.id, pipeline_id="fail-all")

        latest = EnterpriseQualityMetrics.objects.filter(knowledge_document=self.doc).first()
        self.assertIsNotNone(latest)
        self.assertEqual(latest.average_score, valid_avg)

    def test_ml_xai_runs_for_changed_record_beyond_index_100(self):
        from unittest.mock import patch
        # Add 100 extra records so we have 102 total; rec at idx>=100 gets assessed and then changed
        extra = [
            KnowledgeRecord(
                knowledge_document=self.doc,
                entity_type="employee",
                canonical_data={"employee_id": f"EMPX{i}", "department": "QA", "salary": 50000 + i},
            )
            for i in range(100)
        ]
        KnowledgeRecord.objects.bulk_create(extra)
        batch_service = BatchAssessmentService()
        batch_service.assess_document_records(document_id=self.doc.id, pipeline_id="ml-100-1")

        # Modify the very last record (idx == 101)
        last_rec = KnowledgeRecord.objects.filter(knowledge_document=self.doc).order_by("-id").first()
        last_rec.canonical_data = {"employee_id": "EMPX99", "department": "QA", "salary": -999.0}
        last_rec.save()

        seen_skip_ml = []
        orig_assess = batch_service.assessment_service.assess_record
        def spy_assess(record, context, skip_ml=False, **kwargs):
            if record.id == last_rec.id:
                seen_skip_ml.append(skip_ml)
            return orig_assess(record, context, skip_ml=skip_ml, **kwargs)

        with patch.object(batch_service.assessment_service, "assess_record", side_effect=spy_assess):
            batch_service.assess_document_records(document_id=self.doc.id, pipeline_id="ml-100-2")
        self.assertEqual(seen_skip_ml, [False])

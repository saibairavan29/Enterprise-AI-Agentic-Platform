import io
from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from edqi.analyzers.completeness_analyzer import CompletenessAnalyzer
from edqi.models import EnterpriseDataQualityReport, QualityIssue
from edqi.ml_engine.models import PredictionHistory, TrainedModel
from edqi.explainability.models import ExplainabilityReport
from edqi.services.batch_service import BatchAssessmentService
from repository.models import KnowledgeDocument, KnowledgeRecord


class Stage4ProblemIdentificationTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="stage4_tester", password="TestPassword123!")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.rules = {
            "required_fields": ["employee_id", "email", "department", "salary", "joining_date"],
        }

    def test_01_hr_dataset_retains_required_field_validation(self):
        analyzer = CompletenessAnalyzer()
        ctx = type("Ctx", (), {"file_category": "tabular", "entity_type": "employee"})()
        hr_dirty = {"employee_id": "E-1", "email": None, "department": "HR"}
        res = analyzer.analyze(hr_dirty, self.rules, ctx)
        self.assertEqual(res.score, 40.0)
        self.assertEqual(len(res.issues), 3)
        self.assertEqual(res.issues[0]["issue_type"], "MISSING_FIELD")

    def test_02_non_hr_csv_record_assessed_on_actual_schema(self):
        analyzer = CompletenessAnalyzer()
        ctx = type("Ctx", (), {"file_category": "tabular", "entity_type": "sales"})()
        sales_clean = {"Order_ID": "ORD-1", "Customer_Name": "Alice", "Amount": 1200}
        res_clean = analyzer.analyze(sales_clean, self.rules, ctx)
        self.assertEqual(res_clean.score, 100.0)
        self.assertEqual(len(res_clean.issues), 0)

        sales_one_null = {"Order_ID": "ORD-2", "Customer_Name": "", "Amount": 1200, "Region": "North"}
        res_partial = analyzer.analyze(sales_one_null, self.rules, ctx)
        self.assertEqual(res_partial.score, 75.0)
        self.assertEqual(len(res_partial.issues), 1)
        self.assertEqual(res_partial.issues[0]["field_name"], "Customer_Name")

    def test_03_non_hr_docx_pdf_txt_no_false_hr_completeness_penalty(self):
        for title in ["company_report.docx", "handbook.pdf", "notes.txt"]:
            doc = KnowledgeDocument.objects.create(title=title, raw_content="Enterprise summary text.", record_count=1)
            KnowledgeRecord.objects.create(
                knowledge_document=doc,
                entity_type="document",
                canonical_data={"text": "Enterprise summary text with valid content."},
            )
            metrics = BatchAssessmentService().assess_document_records(doc.id, pipeline_id=f"p-{title}")
            self.assertEqual(metrics.record_count, 1)
            rep = EnterpriseDataQualityReport.objects.filter(knowledge_record__knowledge_document=doc).first()
            self.assertEqual(rep.completeness_score, 100.0)

    def test_04_json_completeness_uses_json_null_evidence(self):
        bad_json = b'{"name": "Project A", "owner": null, "budget": null}'
        upload = SimpleUploadedFile("proj.json", bad_json, content_type="application/json")
        resp = self.client.post("/api/v1/edqi/assess/", {"file": upload}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["file_category"], "json")
        self.assertEqual(resp.data["input_features"]["completeness"], 90.0)
        cats = [r["category"] for r in resp.data["recommendations"]]
        self.assertIn("Completeness", cats)

    def test_05_and_06_tabular_missing_cells_generate_structured_completeness_findings(self):
        csv_bytes = (
            "Order_ID,Customer_Name,Email,Amount\n"
            "ORD-1,Alice,alice@corp.in,1000\n"
            "ORD-2,,bob@corp.in,2000\n"
            "ORD-3,,carol@corp.in,3000\n"
        ).encode("utf-8")
        upload = SimpleUploadedFile("sales_missing.csv", csv_bytes, content_type="text/csv")
        resp = self.client.post("/api/v1/edqi/assess/", {"file": upload}, format="multipart")
        self.assertEqual(resp.status_code, 200)

        comp_recs = [r for r in resp.data["recommendations"] if r["category"] == "Completeness"]
        self.assertEqual(len(comp_recs), 1)
        rec = comp_recs[0]
        self.assertEqual(rec["field_name"], "Customer_Name")
        self.assertEqual(rec["affected_records_count"], 2)
        self.assertIn("B3", rec["sample_cell_refs"])
        self.assertIn("B4", rec["sample_cell_refs"])
        self.assertGreater(rec["overall_score_impact"], 0.0)

    def test_07_non_tabular_extraction_and_empty_content_findings(self):
        empty_txt = SimpleUploadedFile("empty_notes.txt", b"   ", content_type="text/plain")
        resp = self.client.post("/api/v1/edqi/assess/", {"file": empty_txt}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(len(resp.data["recommendations"]) >= 1)
        self.assertEqual(resp.data["recommendations"][0]["category"], "Text Completeness")

        short_txt = SimpleUploadedFile("short_notes.txt", b"Hello world", content_type="text/plain")
        resp2 = self.client.post("/api/v1/edqi/assess/", {"file": short_txt}, format="multipart")
        self.assertEqual(resp2.status_code, 200)
        self.assertTrue(any(r["category"] == "Readability" for r in resp2.data["recommendations"]))

    def test_08_and_09_historical_issues_surfaced_without_duplicates(self):
        doc = KnowledgeDocument.objects.create(title="legacy_sales.csv", raw_content="x", record_count=1)
        rec = KnowledgeRecord.objects.create(knowledge_document=doc, canonical_data={"Order_ID": "1"})
        q_rep = EnterpriseDataQualityReport.objects.create(
            knowledge_record=rec,
            overall_quality_score=66.7,
            quality_grade="D",
            completeness_score=0.0,
            validity_score=100.0,
            consistency_score=100.0,
            uniqueness_score=100.0,
            timeliness_score=100.0,
        )
        QualityIssue.objects.create(
            report=q_rep,
            field_name="Customer_Email",
            issue_type="MISSING_FIELD",
            severity="HIGH",
            expected_value="Non-null",
            actual_value="NULL",
            description="Missing Customer_Email",
            suggested_fix="Populate Customer_Email",
            recommendation_confidence=0.9,
        )
        # Duplicate issue row should be deduplicated in Detail API
        QualityIssue.objects.create(
            report=q_rep,
            field_name="Customer_Email",
            issue_type="MISSING_FIELD",
            severity="HIGH",
            expected_value="Non-null",
            actual_value="NULL",
            description="Missing Customer_Email",
            suggested_fix="Populate Customer_Email",
            recommendation_confidence=0.9,
        )
        model = TrainedModel.objects.create(
            model_name="RF_stage4_test", version="2.0.0", algorithm="Random Forest",
            dataset_version="v3.0.0_ABNYC", status="RETIRED", model_path="", pipeline_path="",
        )
        pred = PredictionHistory.objects.create(
            knowledge_record=rec, predicted_grade="Excellent", predicted_probability={"Excellent": 1.0},
            model_name="RF_stage4_test", algorithm="Random Forest", model_version="2.0.0", dataset_version="v3.0.0_ABNYC",
        )
        rep = ExplainabilityReport.objects.create(
            prediction=pred, trained_model=model, overall_prediction="Excellent", confidence_score=1.0,
            raw_shap_values={}, recommendations=[], summary="Summary", explainer_name="None (SHAP Unavailable)", model_version="2.0.0",
        )

        det = self.client.get(f"/api/v1/edqi/explanations/{rep.report_id}/")
        self.assertEqual(det.status_code, 200)
        self.assertEqual(det.data["overall_score"], 66.7)
        self.assertEqual(det.data["quality_grade"], "D")
        self.assertEqual(len(det.data["recommendations"]), 1)
        self.assertEqual(det.data["recommendations"][0]["field_name"], "Customer_Email")

    def test_10_docx_with_hr_keys_not_penalized_as_hr_and_legacy_hr_issues_filtered(self):
        from edqi.services.assessment_service import EnterpriseQualityAssessmentService, AssessmentContext

        doc = KnowledgeDocument.objects.create(title="company_fixture.docx", raw_content="NovaTech revenue 47 crore.", record_count=1)
        rec = KnowledgeRecord.objects.create(
            knowledge_document=doc,
            entity_type="docx",
            canonical_data={
                "employee_id": None,
                "email": None,
                "department": None,
                "salary": None,
                "joining_date": None,
                "text": "NovaTech Solutions annual business report.",
            },
        )
        ctx = AssessmentContext(pipeline_id="p-docx", document_id=doc.id)
        report, issues = EnterpriseQualityAssessmentService().assess_record(rec, ctx)
        self.assertEqual(report.completeness_score, 100.0)
        self.assertEqual(len(issues), 0)

        # Legacy report with old HR MISSING_FIELD issues on a DOCX must not surface fabricated HR fields
        legacy_q = EnterpriseDataQualityReport.objects.create(
            knowledge_record=rec,
            overall_quality_score=66.7,
            quality_grade="D",
            completeness_score=0.0,
            validity_score=100.0,
            consistency_score=100.0,
            uniqueness_score=100.0,
            timeliness_score=100.0,
        )
        for hr_f in ["employee_id", "email", "department", "salary", "joining_date"]:
            QualityIssue.objects.create(
                report=legacy_q, field_name=hr_f, issue_type="MISSING_FIELD",
                severity="HIGH", description=f"Missing {hr_f}", suggested_fix=f"Provide {hr_f}",
            )
        model = TrainedModel.objects.create(
            model_name="RF_docx_reg", version="1.0", algorithm="Random Forest",
            dataset_version="1.0", status="RETIRED", model_path="", pipeline_path="",
        )
        pred = PredictionHistory.objects.create(
            knowledge_record=rec, predicted_grade="Excellent", predicted_probability={"Excellent": 1.0},
            model_name="RF_docx_reg", algorithm="Random Forest", model_version="1.0", dataset_version="1.0",
        )
        rep = ExplainabilityReport.objects.create(
            prediction=pred, trained_model=model, overall_prediction="Excellent", confidence_score=1.0,
            raw_shap_values={}, recommendations=[], summary="Summary", explainer_name="None (SHAP Unavailable)", model_version="1.0",
        )
        det = self.client.get(f"/api/v1/edqi/explanations/{rep.report_id}/")
        self.assertEqual(det.status_code, 200)
        self.assertEqual(det.data["recommendations"], [])

    def test_11_live_company_docx_score_equals_traceability_and_no_drift(self):
        import os
        from django.conf import settings
        docx_path = os.path.join(os.path.dirname(settings.BASE_DIR), "Uploads", "raw", "company.docx")
        if not os.path.exists(docx_path):
            self.skipTest("company.docx fixture not on disk")
        with open(docx_path, "rb") as f:
            upload = SimpleUploadedFile(
                "company.docx",
                f.read(),
                content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        resp = self.client.post("/api/v1/edqi/assess/", {"file": upload}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        d = resp.data
        self.assertEqual(d["file_category"], "text_doc")
        self.assertEqual(d["overall_score"], d["score_traceability"]["final_score"])
        self.assertNotIn("score_discrepancy", d)

        # Repeated detail requests show zero score drift
        det1 = self.client.get(f"/api/v1/edqi/explanations/{d['report_id']}/").data
        det2 = self.client.get(f"/api/v1/edqi/explanations/{d['report_id']}/").data
        self.assertEqual(det1["overall_score"], d["overall_score"])
        self.assertEqual(det1["score_traceability"]["final_score"], d["overall_score"])
        self.assertEqual(det2["overall_score"], det1["overall_score"])
        self.assertNotIn("score_discrepancy", det1)

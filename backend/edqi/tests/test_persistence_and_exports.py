import os
import json
import uuid
from unittest.mock import patch
from django.test import TestCase
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from edqi.models import EnterpriseDataQualityReport, QualityIssue
from edqi.ml_engine.models import PredictionHistory, TrainedModel
from edqi.explainability.models import ExplainabilityReport
from edqi.explainability.report_builder import ExplainabilityReportBuilder
from repository.models import KnowledgeDocument, KnowledgeRecord, RepositoryFolder


REPO_ROOT = os.path.dirname(settings.BASE_DIR)
RF_MODEL_PATH = os.path.join(
    REPO_ROOT, "trained_models", "random_forest", "RF_v2.0.0_20261004_080209", "classifier.joblib"
)
AB_NYC_PIPELINE_PATH = os.path.join(
    REPO_ROOT, "trained_models", "pipelines", "feature_pipeline.joblib"
)


class Stage5PersistenceAndExportsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user_a = User.objects.create_user(
            username="stage5_user_a", email="stage5_user_a@example.com", password="TestPassword123!"
        )
        self.user_b = User.objects.create_user(
            username="stage5_user_b", email="stage5_user_b@example.com", password="TestPassword123!"
        )
        self.client_a = APIClient()
        self.client_a.force_authenticate(user=self.user_a)
        self.client_b = APIClient()
        self.client_b.force_authenticate(user=self.user_b)
        self.anon_client = APIClient()

        self.personal_folder_a = RepositoryFolder.objects.create(
            name="PersonalA", repository_type="personal", owner=self.user_a, logical_path="personal/user_a"
        )
        self.team_folder = RepositoryFolder.objects.create(
            name="TeamShared", repository_type="team", owner=self.user_a, logical_path="team/shared"
        )

    def _csv_upload(self, name="sales_stage5.csv"):
        csv_bytes = (
            "Order_ID,Customer_Name,Email,Amount\n"
            "ORD-1,Alice,alice@corp.in,1000\n"
            "ORD-2,,bad-email,-50\n"
        ).encode("utf-8")
        return SimpleUploadedFile(name, csv_bytes, content_type="text/csv")

    def _ab_nyc_upload(self):
        csv_bytes = (
            "id,name,host_id,host_name,neighbourhood_group,neighbourhood,latitude,longitude,"
            "room_type,price,minimum_nights,number_of_reviews,last_review,reviews_per_month,"
            "calculated_host_listings_count,availability_365\n"
            "2539,Clean & quiet apt home by the park,2787,John,Brooklyn,Kensington,40.64749,-73.97237,"
            "Private room,149,1,9,2018-10-19,0.21,6,365\n"
        ).encode("utf-8")
        return SimpleUploadedFile("ab_nyc_stage5.csv", csv_bytes, content_type="text/csv")

    def test_01_06_07_08_live_csv_persistence_history_and_detail(self):
        resp = self.client_a.post("/api/v1/edqi/assess/", {"file": self._csv_upload()}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        d = resp.data

        # Actual persisted UUIDs (not eval-* or pred-*)
        uuid.UUID(d["report_id"])
        uuid.UUID(d["prediction_id"])
        self.assertTrue(ExplainabilityReport.objects.filter(report_id=d["report_id"]).exists())
        self.assertTrue(PredictionHistory.objects.filter(prediction_id=d["prediction_id"]).exists())

        # Appears in history with exact score & grade
        hist = self.client_a.get("/api/v1/edqi/explanations/")
        self.assertEqual(hist.status_code, 200)
        ids = [r["report_id"] for r in hist.data["results"]]
        self.assertIn(d["report_id"], ids)
        row = next(r for r in hist.data["results"] if r["report_id"] == d["report_id"])
        self.assertEqual(row["overall_score"], d["overall_score"])
        self.assertEqual(row["quality_grade"], d["quality_grade"])

        # Detail API returns exact same run data
        det = self.client_a.get(f"/api/v1/edqi/explanations/{d['report_id']}/")
        self.assertEqual(det.status_code, 200)
        self.assertEqual(det.data["overall_score"], d["overall_score"])
        self.assertEqual(det.data["quality_grade"], d["quality_grade"])
        self.assertEqual(det.data["ml_classification_status"], "NOT_APPLICABLE_DOMAIN_MISMATCH")
        self.assertEqual(len(det.data["recommendations"]), len(d["recommendations"]))

    def test_02_live_docx_single_record_persistence(self):
        doc = KnowledgeDocument.objects.create(
            title="company_stage5.docx",
            folder=self.personal_folder_a,
            owner=self.user_a,
            logical_path="personal/user_a/company_stage5.docx",
            raw_content="Enterprise company overview with fifty words " + ("word " * 45),
            record_count=1,
        )
        rec = KnowledgeRecord.objects.create(
            knowledge_document=doc,
            entity_type="document",
            canonical_data={"text": doc.raw_content},
        )
        resp = self.client_a.post(
            "/api/v1/edqi/assess/",
            {"document_id": str(doc.id), "source_type": "personal"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(EnterpriseDataQualityReport.objects.filter(knowledge_record=rec).exists())
        self.assertTrue(ExplainabilityReport.objects.filter(report_id=resp.data["report_id"]).exists())

    def test_03_04_ab_nyc_persistence_reuses_prediction_and_explanation_without_duplicates(self):
        TrainedModel.objects.create(
            model_name="RF_v2.0.0_stage5",
            version="2.0.0",
            algorithm="Random Forest",
            dataset_version="v3.0.0_ABNYC",
            status="ACTIVE",
            model_health="HEALTHY",
            feature_count=10,
            model_path=RF_MODEL_PATH,
            pipeline_path=AB_NYC_PIPELINE_PATH,
            supports_explainability=True,
            training_configuration={"classes": ["HIGH_QUALITY", "MEDIUM_QUALITY", "POOR_QUALITY"]},
        )
        resp = self.client_a.post("/api/v1/edqi/assess/", {"file": self._ab_nyc_upload()}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(PredictionHistory.objects.count(), 1)
        self.assertEqual(ExplainabilityReport.objects.count(), 1)
        rep = ExplainabilityReport.objects.first()
        self.assertEqual(str(rep.report_id), resp.data["report_id"])
        self.assertEqual(str(rep.prediction.prediction_id), resp.data["prediction_id"])
        self.assertEqual(rep.explainer_name, "SHAP TreeExplainer")

    def test_05_atomic_rollback_when_persistence_fails(self):
        pre_preds = PredictionHistory.objects.count()
        pre_reps = ExplainabilityReport.objects.count()
        with patch.object(ExplainabilityReport.objects, "create", side_effect=RuntimeError("DB write failure")):
            resp = self.client_a.post("/api/v1/edqi/assess/", {"file": self._csv_upload()}, format="multipart")
        self.assertEqual(resp.status_code, 500)
        self.assertEqual(PredictionHistory.objects.count(), pre_preds)
        self.assertEqual(ExplainabilityReport.objects.count(), pre_reps)

    def test_09_10_11_12_json_markdown_csv_exports_and_escaping(self):
        csv_bytes = (
            'Order_ID,Customer_Name,Email,Amount\n'
            'ORD-1,"Doe, ""Jane""",bad-email,-50\n'
        ).encode("utf-8")
        upload = SimpleUploadedFile("escape_test.csv", csv_bytes, content_type="text/csv")
        resp = self.client_a.post("/api/v1/edqi/assess/", {"file": upload}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        rid = resp.data["report_id"]

        # JSON export
        j_resp = self.client_a.get(f"/api/v1/edqi/explanations/{rid}/export/json/")
        self.assertEqual(j_resp.status_code, 200)
        self.assertIn("application/json", j_resp["Content-Type"])
        parsed = json.loads(j_resp.content.decode("utf-8"))
        self.assertEqual(parsed["overall_score"], resp.data["overall_score"])
        self.assertEqual(parsed["quality_grade"], resp.data["quality_grade"])
        self.assertIn("score_traceability", parsed)

        # Markdown export
        m_resp = self.client_a.get(f"/api/v1/edqi/explanations/{rid}/export/md/")
        self.assertEqual(m_resp.status_code, 200)
        self.assertIn("text/markdown", m_resp["Content-Type"])
        md_text = m_resp.content.decode("utf-8")
        self.assertIn("Overall Quality Score", md_text)
        self.assertIn(str(resp.data["quality_grade"]), md_text)

        # CSV export & escaping
        c_resp = self.client_a.get(f"/api/v1/edqi/explanations/{rid}/export/csv/")
        self.assertEqual(c_resp.status_code, 200)
        self.assertIn("text/csv", c_resp["Content-Type"])
        self.assertIn("attachment; filename=", c_resp["Content-Disposition"])
        csv_text = c_resp.content.decode("utf-8")
        self.assertIn("Overall Quality Score", csv_text)
        self.assertIn("QUALITY DIMENSIONS", csv_text)

    def test_13_missing_optional_export_fields_safe(self):
        minimal = {"report_id": "r-1", "recommendations": [{}]}
        md = ExplainabilityReportBuilder.generate_markdown_report(minimal)
        csv_out = ExplainabilityReportBuilder.generate_csv_report(minimal)
        json_out = ExplainabilityReportBuilder.generate_json_report(minimal)
        self.assertIn("N/A", md)
        self.assertIn("EDQI QUALITY & EXPLAINABILITY EXPORT", csv_out)
        self.assertIn("r-1", json_out)

    def test_14_15_invalid_uuid_and_unsupported_export_format(self):
        bad_uuid = self.client_a.get("/api/v1/edqi/explanations/eval-12345/export/json/")
        self.assertEqual(bad_uuid.status_code, 404)

        resp = self.client_a.post("/api/v1/edqi/assess/", {"file": self._csv_upload()}, format="multipart")
        rid = resp.data["report_id"]
        bad_fmt = self.client_a.get(f"/api/v1/edqi/explanations/{rid}/export/xml/")
        self.assertEqual(bad_fmt.status_code, 400)

    def test_16_17_18_personal_isolation_team_access_and_unauth_exports(self):
        # Personal document owned by user_a
        pdoc = KnowledgeDocument.objects.create(
            title="private_a.csv", folder=self.personal_folder_a, owner=self.user_a,
            logical_path="personal/user_a/private_a.csv", raw_content="a,b\n1,2", record_count=1,
        )
        # Team document
        tdoc = KnowledgeDocument.objects.create(
            title="team_shared.csv", folder=self.team_folder, owner=self.user_a,
            logical_path="team/shared/team_shared.csv", raw_content="a,b\n1,2", record_count=1,
        )

        # User B cannot assess user A's personal doc (returns 404 without leaking existence)
        b_assess_p = self.client_b.post("/api/v1/edqi/assess/", {"document_id": str(pdoc.id)}, format="json")
        self.assertEqual(b_assess_p.status_code, 404)

        # User A assesses personal doc -> User B cannot see in history, detail, or export
        a_assess_p = self.client_a.post("/api/v1/edqi/assess/", {"document_id": str(pdoc.id), "source_type": "personal"}, format="json")
        self.assertEqual(a_assess_p.status_code, 200)
        p_rid = a_assess_p.data["report_id"]

        b_hist = self.client_b.get("/api/v1/edqi/explanations/")
        self.assertNotIn(p_rid, [r["report_id"] for r in b_hist.data["results"]])
        self.assertEqual(self.client_b.get(f"/api/v1/edqi/explanations/{p_rid}/").status_code, 404)
        self.assertEqual(self.client_b.get(f"/api/v1/edqi/explanations/{p_rid}/export/json/").status_code, 404)

        # Unauthenticated export rejected
        self.assertEqual(self.anon_client.get(f"/api/v1/edqi/explanations/{p_rid}/export/csv/").status_code, 401)

        # Team document accessible to User B
        a_assess_t = self.client_a.post("/api/v1/edqi/assess/", {"document_id": str(tdoc.id), "source_type": "team"}, format="json")
        self.assertEqual(a_assess_t.status_code, 200)
        t_rid = a_assess_t.data["report_id"]
        self.assertEqual(self.client_b.get(f"/api/v1/edqi/explanations/{t_rid}/").status_code, 200)
        self.assertEqual(self.client_b.get(f"/api/v1/edqi/explanations/{t_rid}/export/md/").status_code, 200)

    def test_19_legacy_assessment_compatibility_and_20_duplicate_submission(self):
        # 19: Legacy report without live_assessment metadata still resolves via EnterpriseDataQualityReport
        tdoc = KnowledgeDocument.objects.create(
            title="legacy.csv", folder=self.team_folder, owner=self.user_a,
            logical_path="team/shared/legacy.csv", raw_content="x", record_count=1,
        )
        rec = KnowledgeRecord.objects.create(knowledge_document=tdoc, canonical_data={"Order_ID": "1"})
        EnterpriseDataQualityReport.objects.create(
            knowledge_record=rec, overall_quality_score=84.0, quality_grade="B",
            completeness_score=80.0, validity_score=90.0, consistency_score=80.0, uniqueness_score=85.0, timeliness_score=85.0,
        )
        m = TrainedModel.objects.create(
            model_name="RF_legacy_s5", version="1.0", algorithm="Random Forest", dataset_version="1.0", status="RETIRED", model_path="", pipeline_path="",
        )
        pred = PredictionHistory.objects.create(
            knowledge_record=rec, predicted_grade="Good", predicted_probability={"Good": 1.0},
            model_name="RF_legacy_s5", algorithm="Random Forest", model_version="1.0", dataset_version="1.0",
        )
        rep = ExplainabilityReport.objects.create(
            prediction=pred, trained_model=m, overall_prediction="Good", confidence_score=1.0,
            raw_shap_values={}, recommendations=[], summary="Legacy", explainer_name="None (SHAP Unavailable)", model_version="1.0",
        )
        det = self.client_a.get(f"/api/v1/edqi/explanations/{rep.report_id}/")
        self.assertEqual(det.status_code, 200)
        self.assertEqual(det.data["overall_score"], 84.0)
        self.assertEqual(det.data["quality_grade"], "B")

        # 20: Duplicate submission creates distinct run UUIDs without crashing
        r1 = self.client_a.post("/api/v1/edqi/assess/", {"file": self._csv_upload("dup.csv")}, format="multipart")
        r2 = self.client_a.post("/api/v1/edqi/assess/", {"file": self._csv_upload("dup.csv")}, format="multipart")
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertNotEqual(r1.data["report_id"], r2.data["report_id"])

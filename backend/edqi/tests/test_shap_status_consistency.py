import os
from unittest.mock import patch
from django.test import TestCase
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from edqi.ml_engine.models import TrainedModel, PredictionHistory
from edqi.explainability.models import ExplainabilityReport
from repository.models import KnowledgeDocument, KnowledgeRecord, RepositoryFolder


REPO_ROOT = os.path.dirname(settings.BASE_DIR)
RF_MODEL_PATH = os.path.join(
    REPO_ROOT, "trained_models", "random_forest", "RF_v2.0.0_20261004_080209", "classifier.joblib"
)
AB_NYC_PIPELINE_PATH = os.path.join(
    REPO_ROOT, "trained_models", "pipelines", "feature_pipeline.joblib"
)


class WorkstreamBShapStatusConsistencyTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username="wb_tester", email="wb_tester@example.com", password="TestPassword123!"
        )
        self.other_user = User.objects.create_user(
            username="wb_other", email="wb_other@example.com", password="TestPassword123!"
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.other_client = APIClient()
        self.other_client.force_authenticate(user=self.other_user)

    def _ab_nyc_upload(self):
        csv_bytes = (
            "id,name,host_id,host_name,neighbourhood_group,neighbourhood,latitude,longitude,"
            "room_type,price,minimum_nights,number_of_reviews,last_review,reviews_per_month,"
            "calculated_host_listings_count,availability_365\n"
            "2539,Clean & quiet apt home by the park,2787,John,Brooklyn,Kensington,40.64749,-73.97237,"
            "Private room,149,1,9,2018-10-19,0.21,6,365\n"
        ).encode("utf-8")
        return SimpleUploadedFile("ab_nyc_wb.csv", csv_bytes, content_type="text/csv")

    def _register_ab_nyc_rf(self):
        return TrainedModel.objects.create(
            model_name="RF_v2.0.0_wb_test",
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

    def test_a_ab_nyc_compatible_ml_and_shap_available_across_all_apis(self):
        self._register_ab_nyc_rf()
        resp = self.client.post("/api/v1/edqi/assess/", {"file": self._ab_nyc_upload()}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        d = resp.data
        self.assertEqual(d["ml_classification_status"], "AVAILABLE")
        self.assertEqual(d["shap_status"], "AVAILABLE")
        self.assertEqual(d["explainer_name"], "SHAP TreeExplainer")
        self.assertIn(d["overall_prediction"], ["HIGH_QUALITY", "MEDIUM_QUALITY", "POOR_QUALITY"])

        hist = self.client.get("/api/v1/edqi/explanations/").data["results"][0]
        self.assertEqual(hist["ml_classification_status"], "AVAILABLE")
        self.assertEqual(hist["shap_status"], "AVAILABLE")
        self.assertEqual(hist["explainer_name"], "SHAP TreeExplainer")

        det = self.client.get(f"/api/v1/edqi/explanations/{d['report_id']}/").data
        self.assertEqual(det["ml_classification_status"], "AVAILABLE")
        self.assertEqual(det["shap_status"], "AVAILABLE")
        self.assertEqual(det["explainer_name"], "SHAP TreeExplainer")

    def test_b_ab_nyc_shap_failure_keeps_ml_available_and_sets_shap_unavailable(self):
        self._register_ab_nyc_rf()
        with patch(
            "edqi.explainability.engines.shap_engine.SHAPTreeExplainer.explain",
            side_effect=RuntimeError("TreeExplainer init failed"),
        ):
            resp = self.client.post("/api/v1/edqi/assess/", {"file": self._ab_nyc_upload()}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        d = resp.data
        self.assertEqual(d["ml_classification_status"], "AVAILABLE")
        self.assertIn(d["overall_prediction"], ["HIGH_QUALITY", "MEDIUM_QUALITY", "POOR_QUALITY"])
        self.assertEqual(d["shap_status"], "UNAVAILABLE")
        self.assertEqual(d["explainer_name"], "SHAP Unavailable")
        self.assertEqual(d["raw_shap_values"], {})
        self.assertIn("TreeExplainer init failed", d["processing_trace"].get("shap_failure_reason", ""))

        hist = self.client.get("/api/v1/edqi/explanations/").data["results"][0]
        self.assertEqual(hist["ml_classification_status"], "AVAILABLE")
        self.assertEqual(hist["shap_status"], "UNAVAILABLE")

        det = self.client.get(f"/api/v1/edqi/explanations/{d['report_id']}/").data
        self.assertEqual(det["ml_classification_status"], "AVAILABLE")
        self.assertEqual(det["shap_status"], "UNAVAILABLE")

    def test_c_non_ab_nyc_csv_reports_not_applicable_and_no_fake_prediction(self):
        for fname in ["Persons.csv", "EDQI_Dirty_Sales_100.csv"]:
            csv_bytes = b"Order_ID,Customer_Name,Email,Amount\n1,Alice,alice@corp.in,500\n"
            upload = SimpleUploadedFile(fname, csv_bytes, content_type="text/csv")
            resp = self.client.post("/api/v1/edqi/assess/", {"file": upload}, format="multipart")
            self.assertEqual(resp.status_code, 200)
            d = resp.data
            self.assertEqual(d["ml_classification_status"], "NOT_APPLICABLE_DOMAIN_MISMATCH")
            self.assertEqual(d["shap_status"], "NOT_APPLICABLE")
            self.assertEqual(d["explainer_name"], "Not Applicable (Deterministic EDQI)")
            self.assertIsNone(d["overall_prediction"])

            hist = self.client.get("/api/v1/edqi/explanations/").data["results"][0]
            self.assertEqual(hist["ml_classification_status"], "NOT_APPLICABLE_DOMAIN_MISMATCH")
            self.assertEqual(hist["shap_status"], "NOT_APPLICABLE")
            self.assertIsNone(hist["overall_prediction"])

            det = self.client.get(f"/api/v1/edqi/explanations/{d['report_id']}/").data
            self.assertEqual(det["ml_classification_status"], "NOT_APPLICABLE_DOMAIN_MISMATCH")
            self.assertEqual(det["shap_status"], "NOT_APPLICABLE")
            self.assertIsNone(det["overall_prediction"])

    def test_d_non_tabular_documents_report_not_applicable(self):
        for fname, ctype, content in [
            ("company.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"not-a-zip-fallback"),
            ("handbook.pdf", "application/pdf", b"%PDF-1.4 sample"),
            ("notes.txt", "text/plain", b"Enterprise summary text with enough words " + b"word " * 35),
        ]:
            upload = SimpleUploadedFile(fname, content, content_type=ctype)
            resp = self.client.post("/api/v1/edqi/assess/", {"file": upload}, format="multipart")
            self.assertEqual(resp.status_code, 200)
            d = resp.data
            self.assertEqual(d["ml_classification_status"], "NOT_APPLICABLE")
            self.assertEqual(d["shap_status"], "NOT_APPLICABLE")
            self.assertEqual(d["explainer_name"], "Not Applicable (Deterministic EDQI)")
            self.assertIsNone(d["overall_prediction"])

            det = self.client.get(f"/api/v1/edqi/explanations/{d['report_id']}/").data
            self.assertEqual(det["ml_classification_status"], "NOT_APPLICABLE")
            self.assertEqual(det["shap_status"], "NOT_APPLICABLE")
            self.assertIsNone(det["overall_prediction"])

    def test_e_and_f_legacy_unknown_status_and_personal_isolation(self):
        folder = RepositoryFolder.objects.create(
            name="WBPersonal", repository_type="personal", owner=self.user, logical_path="personal/wb_tester"
        )
        doc = KnowledgeDocument.objects.create(
            title="legacy_sales.csv", folder=folder, owner=self.user,
            logical_path="personal/wb_tester/legacy_sales.csv", raw_content="a,b", record_count=1,
        )
        rec = KnowledgeRecord.objects.create(knowledge_document=doc, canonical_data={"Order_ID": "1"})
        m = TrainedModel.objects.create(
            model_name="RF_wb_legacy", version="1.0", algorithm="Random Forest",
            dataset_version="1.0", status="RETIRED", model_path="", pipeline_path="",
        )
        pred = PredictionHistory.objects.create(
            knowledge_record=rec, predicted_grade="Excellent", predicted_probability={"Excellent": 1.0},
            model_name="RF_wb_legacy", algorithm="Random Forest", model_version="1.0", dataset_version="1.0",
        )
        rep = ExplainabilityReport.objects.create(
            prediction=pred, trained_model=m, overall_prediction="Excellent", confidence_score=1.0,
            raw_shap_values={}, recommendations=[], summary="Legacy", explainer_name="None (SHAP Unavailable)", model_version="1.0",
        )

        hist = self.client.get("/api/v1/edqi/explanations/").data["results"][0]
        self.assertEqual(hist["shap_status"], "UNKNOWN_LEGACY")

        # Personal isolation preserved
        other_hist = self.other_client.get("/api/v1/edqi/explanations/").data["results"]
        self.assertNotIn(str(rep.report_id), [x["report_id"] for x in other_hist])
        self.assertEqual(self.other_client.get(f"/api/v1/edqi/explanations/{rep.report_id}/").status_code, 404)

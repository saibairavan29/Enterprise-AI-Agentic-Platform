import io
import json
from unittest.mock import patch

import docx
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from PIL import Image
from rest_framework.test import APIClient

from edqi.explainability.views import _run_shadow_safely
from repository.models import KnowledgeDocument, KnowledgeRecord, RepositoryFolder

User = get_user_model()


class TestEDQIP1P2Consolidated(TestCase):
    def setUp(self):
        self.user_a = User.objects.create_user(username="p1p2_user_a", email="a@edqi.local", password="Pass1234!")
        self.user_b = User.objects.create_user(username="p1p2_user_b", email="b@edqi.local", password="Pass1234!")
        self.client_a = APIClient()
        self.client_a.force_authenticate(user=self.user_a)
        self.client_b = APIClient()
        self.client_b.force_authenticate(user=self.user_b)
        self.anon_client = APIClient()

    @staticmethod
    def _csv_bytes():
        return b"Order_ID,Amount,Category\n1,100,Sales\n2,250,Tech\n"

    @staticmethod
    def _json_bytes():
        return json.dumps([
            {"id": 1, "name": "Item A", "score": 90},
            {"id": 2, "name": "Item B", "score": 85},
        ]).encode("utf-8")

    @staticmethod
    def _txt_bytes():
        return ("2025-01-01 10:00:00 INFO Service started\n" * 15).encode("utf-8")

    def test_p1_1_shadow_exception_logged_with_stage_and_safe_response(self):
        with patch(
            "edqi.feature_engineering.universal.shadow_service.ShadowAssessmentService.assess",
            side_effect=RuntimeError("Secret internal DB string 12345"),
        ):
            with self.assertLogs("edqi.explainability.views", level="ERROR") as cm:
                res = _run_shadow_safely(self._csv_bytes(), "bad.csv", "csv", include_shap=True)
        self.assertEqual(res["metadata"]["shadow_status"], "FAILED")
        self.assertEqual(res["metadata"]["execution_stage"], "shadow_execution")
        self.assertNotIn("12345", res["metadata"]["reason"])
        self.assertTrue(any("Secret internal DB string 12345" in msg for msg in cm.output))

    def test_p1_1_shap_exception_preserves_prediction(self):
        with patch(
            "edqi.feature_engineering.universal.shap_service.UniversalShapExplainer.explain",
            side_effect=ValueError("SHAP explainer crashed"),
        ):
            resp = self.client_a.post(
                "/api/v1/edqi/assess/",
                {"file": SimpleUploadedFile("shap_fail.csv", self._csv_bytes(), content_type="text/csv")},
                format="multipart",
            )
        self.assertEqual(resp.status_code, 200)
        sh = resp.data["exploratory_shadow"]
        self.assertEqual(sh["model_executions"][0]["execution_status"], "COMPLETED")
        self.assertEqual(sh["shap_explanation"]["explanation_status"], "FAILED")
        self.assertEqual(resp.data["overall_ml_status"], "APPLIED")

    def test_p1_2_and_p1_4_history_exposes_universal_ml_and_json_shap_without_rerun(self):
        for fname, content, ctype in [
            ("hist_sales.csv", self._csv_bytes(), "text/csv"),
            ("movies_test.json", self._json_bytes(), "application/json"),
            ("README.txt", self._txt_bytes(), "text/plain"),
        ]:
            r = self.client_a.post(
                "/api/v1/edqi/assess/",
                {"file": SimpleUploadedFile(fname, content, content_type=ctype)},
                format="multipart",
            )
            self.assertEqual(r.status_code, 200)

        with patch(
            "edqi.feature_engineering.universal.shadow_service.ShadowAssessmentService.assess",
            side_effect=AssertionError("History must not re-run inference"),
        ):
            hist = self.client_a.get("/api/v1/edqi/explanations/")
        self.assertEqual(hist.status_code, 200)
        by_file = {row["source_file"]: row for row in hist.data["results"]}

        for fname in ("hist_sales.csv", "movies_test.json", "README.txt"):
            row = by_file[fname]
            self.assertEqual(row["overall_ml_status"], "APPLIED", msg=fname)
            self.assertIsNotNone(row["exploratory_shadow"], msg=fname)
            self.assertEqual(row["exploratory_shadow"]["shap_status"], "AVAILABLE", msg=fname)
            self.assertTrue(
                any(m["execution_status"] == "COMPLETED" for m in row["exploratory_shadow"]["model_executions"]),
                msg=fname,
            )

    def test_p1_3_task_b_partial_failure_and_total_failure(self):
        from edqi.feature_engineering.universal.shadow_service import ShadowAssessmentService
        svc = ShadowAssessmentService()
        orig_predict = svc._predict_task

        def fail_dt(model_key, X_df, warning):
            if model_key == "task_b_dt":
                return (
                    {"prediction_status": "FAILED", "predicted_class": None, "class_probabilities": None, "reason": "DT failed"},
                    None, None, "FAILED",
                    {"model_key": "task_b_dt", "model_name": "Task B Decision Tree", "model_version": "N/A", "model_type": "DecisionTreeClassifier", "execution_status": "MODEL_EXECUTION_FAILED", "predicted_class": None, "class_probabilities": None, "confidence": None, "failure_reason": "DT failed"},
                )
            return orig_predict(model_key, X_df, warning)

        def fail_rf(model_key, X_df, warning):
            if model_key == "task_b_rf":
                return (
                    {"prediction_status": "FAILED", "predicted_class": None, "class_probabilities": None, "reason": "RF failed"},
                    None, None, "FAILED",
                    {"model_key": "task_b_rf", "model_name": "Task B Random Forest", "model_version": "N/A", "model_type": "RandomForestClassifier", "execution_status": "MODEL_EXECUTION_FAILED", "predicted_class": None, "class_probabilities": None, "confidence": None, "failure_reason": "RF failed"},
                )
            return orig_predict(model_key, X_df, warning)

        import tempfile, os
        with tempfile.NamedTemporaryFile(delete=False, suffix=".txt") as tmp:
            tmp.write(self._txt_bytes())
            tmp_path = tmp.name
        try:
            with patch.object(svc, "_predict_task", side_effect=fail_dt):
                res1 = svc.assess(tmp_path, source_file_name="a.txt", explicit_format="TXT", enabled=True, include_shap=True)
            self.assertEqual(res1["metadata"]["shadow_status"], "PARTIALLY_COMPLETED")
            self.assertEqual(res1["extraction_quality_prediction"]["prediction_status"], "COMPLETED")
            self.assertEqual(len(res1["shap_explanations"]), 1)

            with patch.object(svc, "_predict_task", side_effect=fail_rf):
                res2 = svc.assess(tmp_path, source_file_name="a.txt", explicit_format="TXT", enabled=True, include_shap=True)
            self.assertEqual(res2["metadata"]["shadow_status"], "PARTIALLY_COMPLETED")
            self.assertEqual(res2["extraction_quality_prediction"]["prediction_status"], "COMPLETED")
            self.assertEqual(len(res2["shap_explanations"]), 1)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_p2_1_overall_ml_status_semantics(self):
        # 1. TXT -> APPLIED
        r_txt = self.client_a.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("ok.txt", self._txt_bytes(), content_type="text/plain")},
            format="multipart",
        )
        self.assertEqual(r_txt.status_code, 200)
        self.assertEqual(r_txt.data["overall_ml_status"], "APPLIED")

        # 2. CSV with shadow disabled + Isolation Forest applied -> ANOMALY_DETECTION_ONLY
        mock_app = {
            "random_forest": {"status": "NOT APPLICABLE", "reason": "AB_NYC_2019 domain mismatch"},
            "xgboost": {"status": "NOT APPLICABLE", "reason": "AB_NYC_2019 domain mismatch"},
            "isolation_forest": {"status": "APPLIED", "model_version": "ISO_v1"},
        }
        with patch(
            "edqi.ml_engine.repositories.training_repository.TrainingRepository.get_models_applicability",
            return_value=mock_app,
        ), patch(
            "edqi.ml_engine.services.prediction_service.PredictionService.predict_tabular_anomaly",
            return_value={"anomaly_status": "AVAILABLE", "is_anomaly": False, "anomaly_score": 0.12},
        ):
            r_iso = self.client_a.post(
                "/api/v1/edqi/assess/",
                {"file": SimpleUploadedFile("iso.csv", self._csv_bytes(), content_type="text/csv"), "enable_shadow": "false"},
                format="multipart",
            )
        self.assertEqual(r_iso.status_code, 200)
        self.assertEqual(r_iso.data["overall_ml_status"], "ANOMALY_DETECTION_ONLY")

        # 3. CSV with shadow failing while Isolation Forest succeeds -> PARTIALLY_APPLIED
        with patch(
            "edqi.ml_engine.repositories.training_repository.TrainingRepository.get_models_applicability",
            return_value=mock_app,
        ), patch(
            "edqi.ml_engine.services.prediction_service.PredictionService.predict_tabular_anomaly",
            return_value={"anomaly_status": "AVAILABLE", "is_anomaly": False, "anomaly_score": 0.12},
        ), patch(
            "edqi.feature_engineering.universal.shadow_service.ShadowAssessmentService.assess",
            side_effect=RuntimeError("shadow error"),
        ):
            r_part = self.client_a.post(
                "/api/v1/edqi/assess/",
                {"file": SimpleUploadedFile("part.csv", self._csv_bytes(), content_type="text/csv")},
                format="multipart",
            )
        self.assertEqual(r_part.status_code, 200)
        self.assertEqual(r_part.data["overall_ml_status"], "PARTIALLY_APPLIED")

        # 4. DOCX -> NOT_SUPPORTED
        d = docx.Document()
        d.add_paragraph("Simple policy paragraph.")
        dbuf = io.BytesIO()
        d.save(dbuf)
        r_doc = self.client_a.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("doc.docx", dbuf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            format="multipart",
        )
        self.assertEqual(r_doc.status_code, 200)
        self.assertEqual(r_doc.data["overall_ml_status"], "NOT_SUPPORTED")

        # 5. TXT with shadow failing -> FAILED
        with patch(
            "edqi.feature_engineering.universal.shadow_service.ShadowAssessmentService.assess",
            side_effect=RuntimeError("total fail"),
        ):
            r_fail = self.client_a.post(
                "/api/v1/edqi/assess/",
                {"file": SimpleUploadedFile("fail.txt", self._txt_bytes(), content_type="text/plain")},
                format="multipart",
            )
        self.assertEqual(r_fail.status_code, 200)
        self.assertEqual(r_fail.data["overall_ml_status"], "FAILED")

    def test_security_personal_and_team_isolation_across_endpoints(self):
        personal_folder = RepositoryFolder.objects.create(name="personal", repository_type="personal", owner=self.user_a)
        p_doc = KnowledgeDocument.objects.create(
            title="secret_personal.csv",
            owner=self.user_a,
            folder=personal_folder,
            logical_path="personal/secret_personal.csv",
            record_count=2,
        )
        KnowledgeRecord.objects.create(knowledge_document=p_doc, canonical_data={"id": "1", "val": "10"})
        KnowledgeRecord.objects.create(knowledge_document=p_doc, canonical_data={"id": "2", "val": "20"})

        team_folder = RepositoryFolder.objects.create(name="team", repository_type="team", owner=self.user_a)
        t_doc = KnowledgeDocument.objects.create(
            title="shared_team.csv",
            owner=self.user_a,
            folder=team_folder,
            logical_path="team/shared_team.csv",
            record_count=2,
        )
        KnowledgeRecord.objects.create(knowledge_document=t_doc, canonical_data={"id": "1", "val": "10"})
        KnowledgeRecord.objects.create(knowledge_document=t_doc, canonical_data={"id": "2", "val": "20"})

        r_pers = self.client_a.post("/api/v1/edqi/assess/", {"document_id": str(p_doc.id), "source_type": "personal"}, format="json")
        self.assertEqual(r_pers.status_code, 200)
        pers_rep = r_pers.data["report_id"]
        pers_pred = r_pers.data["prediction_id"]

        r_team = self.client_a.post("/api/v1/edqi/assess/", {"document_id": str(t_doc.id), "source_type": "team"}, format="json")
        self.assertEqual(r_team.status_code, 200)
        team_rep = r_team.data["report_id"]

        # User B cannot access User A's personal report detail, export, or recommendations
        self.assertEqual(self.client_b.get(f"/api/v1/edqi/explanations/{pers_rep}/").status_code, 404)
        self.assertEqual(self.client_b.get(f"/api/v1/edqi/explanations/{pers_rep}/export/json/").status_code, 404)
        self.assertEqual(self.client_b.get(f"/api/v1/edqi/recommendations/{pers_pred}/").status_code, 404)

        hist_b = self.client_b.get("/api/v1/edqi/explanations/").data["results"]
        self.assertNotIn(pers_rep, {x["report_id"] for x in hist_b})
        self.assertIn(team_rep, {x["report_id"] for x in hist_b})

        recs_b = self.client_b.get("/api/v1/edqi/recommendations/").data
        self.assertNotIn(pers_rep, {x["report_id"] for x in recs_b})

        # User B CAN access team report detail
        self.assertEqual(self.client_b.get(f"/api/v1/edqi/explanations/{team_rep}/").status_code, 200)

        # Unauthenticated rejected
        self.assertIn(self.anon_client.get("/api/v1/edqi/explanations/").status_code, (401, 403))
        self.assertIn(self.anon_client.get("/api/v1/edqi/recommendations/").status_code, (401, 403))

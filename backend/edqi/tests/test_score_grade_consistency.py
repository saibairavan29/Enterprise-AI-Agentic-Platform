import os
from datetime import timedelta
from django.test import TestCase
from django.conf import settings
from django.utils import timezone
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from edqi.models import EnterpriseDataQualityReport
from edqi.calculators.quality_score import QualityScoreCalculator
from edqi.calculators.quality_grade import QualityGradeCalculator
from edqi.rules.rules_loader import QualityRulesLoader
from edqi.ml_engine.models import PredictionHistory, TrainedModel
from edqi.explainability.models import ExplainabilityReport
from repository.models import KnowledgeDocument, KnowledgeRecord


class Stage3ScoreGradeConsistencyTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="stage3_tester", password="TestPassword123!")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

        self.doc = KnowledgeDocument.objects.create(
            title="stage3_sample.csv",
            raw_content="sample",
            record_count=1,
        )
        self.rec = KnowledgeRecord.objects.create(
            knowledge_document=self.doc,
            canonical_data={"Order_ID": "1"},
        )
        self.model = TrainedModel.objects.create(
            model_name="RF_stage3_test",
            version="2.0.0",
            algorithm="Random Forest",
            dataset_version="v3.0.0_ABNYC",
            status="RETIRED",
            model_path="",
            pipeline_path="",
        )

    def test_01_edqi_dirty_sales_100_score_and_grade(self):
        csv_path = os.path.join(
            os.path.dirname(settings.BASE_DIR), "Uploads", "raw", "EDQI_Dirty_Sales_100.csv"
        )
        if not os.path.exists(csv_path):
            self.skipTest("EDQI_Dirty_Sales_100.csv not present on disk")
        with open(csv_path, "rb") as f:
            upload = SimpleUploadedFile("EDQI_Dirty_Sales_100.csv", f.read(), content_type="text/csv")
        resp = self.client.post("/api/v1/edqi/assess/", {"file": upload}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["overall_score"], 97.1)
        self.assertEqual(resp.data["quality_grade"], "A+")

    def test_02_weights_and_grade_thresholds_unchanged(self):
        rules = QualityRulesLoader.load_rules()
        self.assertEqual(
            rules["quality_weights"],
            {"completeness": 0.30, "validity": 0.25, "consistency": 0.20, "uniqueness": 0.15, "timeliness": 0.10},
        )
        self.assertEqual(
            QualityScoreCalculator.CATEGORY_WEIGHTS["tabular"],
            {"completeness": 0.30, "validity": 0.25, "consistency": 0.20, "uniqueness": 0.15, "timeliness": 0.10},
        )
        boundaries = {
            97.1: "A+",
            95.0: "A+",
            94.9: "A",
            90.0: "A",
            85.0: "B",
            80.0: "B",
            75.0: "C",
            70.0: "C",
            66.7: "D",
            60.0: "D",
            59.9: "F",
            0.0: "F",
        }
        for score, expected_grade in boundaries.items():
            self.assertEqual(QualityGradeCalculator.calculate_grade(score, {}), expected_grade)

    def _create_persisted_pair(self, overall_score, grade, explainer_name="None (SHAP Unavailable)", exec_trace=None, dim_scores=None):
        dims = dim_scores or {
            "completeness": 0.0,
            "validity": 100.0,
            "consistency": 100.0,
            "uniqueness": 100.0,
            "timeliness": 100.0,
        }
        q_rep = EnterpriseDataQualityReport.objects.create(
            knowledge_record=self.rec,
            overall_quality_score=overall_score,
            quality_grade=grade,
            completeness_score=dims["completeness"],
            validity_score=dims["validity"],
            consistency_score=dims["consistency"],
            uniqueness_score=dims["uniqueness"],
            timeliness_score=dims["timeliness"],
        )
        pred = PredictionHistory.objects.create(
            knowledge_record=self.rec,
            predicted_grade="Excellent",
            predicted_probability={"Excellent": 1.0},
            model_name="RF_stage3_test",
            algorithm="Random Forest",
            model_version="2.0.0",
            dataset_version="v3.0.0_ABNYC",
            execution_trace=exec_trace if exec_trace is not None else {},
        )
        rep = ExplainabilityReport.objects.create(
            prediction=pred,
            trained_model=self.model,
            overall_prediction="Excellent",
            confidence_score=1.0,
            raw_shap_values={},
            recommendations=[],
            summary="Summary",
            explainer_name=explainer_name,
            model_version="2.0.0",
        )
        return q_rep, pred, rep

    def test_03_and_04_history_and_detail_return_same_authoritative_score_and_grade(self):
        _, _, rep = self._create_persisted_pair(66.7, "D")

        hist_resp = self.client.get("/api/v1/edqi/explanations/")
        self.assertEqual(hist_resp.status_code, 200)
        row = hist_resp.data["results"][0]
        self.assertEqual(row["overall_score"], 66.7)
        self.assertEqual(row["quality_grade"], "D")
        self.assertEqual(row["overall_prediction"], "Excellent")

        det_resp = self.client.get(f"/api/v1/edqi/explanations/{rep.report_id}/")
        self.assertEqual(det_resp.status_code, 200)
        self.assertEqual(det_resp.data["overall_score"], 66.7)
        self.assertEqual(det_resp.data["quality_grade"], "D")
        self.assertEqual(det_resp.data["overall_prediction"], "Excellent")

    def test_05_traceability_mismatch_does_not_overwrite_authoritative_score(self):
        # Persisted overall_quality_score is 66.7 (D), while dim_scores (0,100,100,100,100) sum to 70.0
        _, _, rep = self._create_persisted_pair(66.7, "D")
        det_resp = self.client.get(f"/api/v1/edqi/explanations/{rep.report_id}/")
        self.assertEqual(det_resp.status_code, 200)
        self.assertEqual(det_resp.data["overall_score"], 66.7)
        self.assertEqual(det_resp.data["quality_grade"], "D")
        self.assertIn("score_discrepancy", det_resp.data)
        self.assertEqual(det_resp.data["score_discrepancy"]["persisted_score"], 66.7)
        self.assertEqual(det_resp.data["score_discrepancy"]["traceability_score"], 70.0)

    def test_06_ab_nyc_features_never_overwrite_or_fabricate_edqi_score(self):
        ab_trace = {
            "input_features": {
                "price_log": 4.615,
                "minimum_nights_log": 0.693,
                "latitude_raw": 40.7128,
                "longitude_raw": -74.006,
            }
        }
        pred = PredictionHistory.objects.create(
            knowledge_record=self.rec,
            predicted_grade="HIGH_QUALITY",
            predicted_probability={"HIGH_QUALITY": 0.9},
            model_name="RF_stage3_test",
            algorithm="Random Forest",
            model_version="2.0.0",
            dataset_version="v3.0.0_ABNYC",
            execution_trace=ab_trace,
        )
        rep = ExplainabilityReport.objects.create(
            prediction=pred,
            trained_model=self.model,
            overall_prediction="HIGH_QUALITY",
            confidence_score=0.9,
            raw_shap_values={"price_log": 0.1},
            recommendations=[],
            summary="Summary",
            explainer_name="SHAP TreeExplainer",
            model_version="2.0.0",
        )
        det_resp = self.client.get(f"/api/v1/edqi/explanations/{rep.report_id}/")
        self.assertEqual(det_resp.status_code, 200)
        self.assertIsNone(det_resp.data["overall_score"])
        self.assertIsNone(det_resp.data["quality_grade"])

    def test_07_genuine_shap_explainer_name_preserved(self):
        _, _, rep = self._create_persisted_pair(85.0, "B", explainer_name="SHAP TreeExplainer")
        hist_resp = self.client.get("/api/v1/edqi/explanations/")
        self.assertEqual(hist_resp.data["results"][0]["explainer_name"], "SHAP TreeExplainer")
        det_resp = self.client.get(f"/api/v1/edqi/explanations/{rep.report_id}/")
        self.assertEqual(det_resp.data["explainer_name"], "SHAP TreeExplainer")

    def test_08_history_handles_multiple_assessment_records_deterministically(self):
        older = EnterpriseDataQualityReport.objects.create(
            knowledge_record=self.rec,
            overall_quality_score=55.0,
            quality_grade="F",
            completeness_score=55.0,
            validity_score=55.0,
            consistency_score=55.0,
            uniqueness_score=55.0,
            timeliness_score=55.0,
        )
        EnterpriseDataQualityReport.objects.filter(pk=older.pk).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        _, _, rep = self._create_persisted_pair(82.5, "B")

        hist_resp = self.client.get("/api/v1/edqi/explanations/")
        self.assertEqual(hist_resp.status_code, 200)
        self.assertEqual(hist_resp.data["results"][0]["overall_score"], 82.5)
        self.assertEqual(hist_resp.data["results"][0]["quality_grade"], "B")
        det_resp = self.client.get(f"/api/v1/edqi/explanations/{rep.report_id}/")
        self.assertEqual(det_resp.data["overall_score"], 82.5)
        self.assertEqual(det_resp.data["quality_grade"], "B")

    def test_09_missing_score_returns_none_without_grade(self):
        pred = PredictionHistory.objects.create(
            knowledge_record=self.rec,
            predicted_grade="Excellent",
            predicted_probability={"Excellent": 1.0},
            model_name="RF_stage3_test",
            algorithm="Random Forest",
            model_version="2.0.0",
            dataset_version="v3.0.0_ABNYC",
            execution_trace={},
        )
        rep = ExplainabilityReport.objects.create(
            prediction=pred,
            trained_model=self.model,
            overall_prediction="Excellent",
            confidence_score=1.0,
            raw_shap_values={},
            recommendations=[],
            summary="Summary",
            explainer_name="None (SHAP Unavailable)",
            model_version="2.0.0",
        )
        hist_resp = self.client.get("/api/v1/edqi/explanations/")
        self.assertIsNone(hist_resp.data["results"][0]["overall_score"])
        self.assertIsNone(hist_resp.data["results"][0]["quality_grade"])
        det_resp = self.client.get(f"/api/v1/edqi/explanations/{rep.report_id}/")
        self.assertIsNone(det_resp.data["overall_score"])
        self.assertIsNone(det_resp.data["quality_grade"])

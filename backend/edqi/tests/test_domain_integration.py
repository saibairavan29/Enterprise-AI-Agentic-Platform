import os
import io
from django.test import TestCase
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from edqi.ml_engine.models import TrainedModel, PredictionHistory
from edqi.explainability.models import ExplainabilityReport
from edqi.ml_engine.services.prediction_service import PredictionService
from edqi.explainability.explanation_service import ExplanationService
from edqi.ml_engine.validators.feature_schema_validator import EXPECTED_FEATURES
from edqi.explainability.views import is_ab_nyc_compatible


REPO_ROOT = os.path.dirname(settings.BASE_DIR)
RF_MODEL_PATH = os.path.join(
    REPO_ROOT, "trained_models", "random_forest", "RF_v2.0.0_20261004_080209", "classifier.joblib"
)
AB_NYC_PIPELINE_PATH = os.path.join(
    REPO_ROOT, "trained_models", "pipelines", "feature_pipeline.joblib"
)
LEGACY_EDQI_PIPELINE_PATH = os.path.join(
    settings.BASE_DIR, "edqi", "ml_engine", "artifacts", "common", "feature_pipeline.joblib"
)
ISO_MODEL_PATH = os.path.join(
    REPO_ROOT, "trained_models", "isolation_forest", "ISO_v1.0.0_20260922_102725", "detector.joblib"
)


def _sample_ab_nyc_csv_bytes():
    csv_text = (
        "id,name,host_id,host_name,neighbourhood_group,neighbourhood,latitude,longitude,"
        "room_type,price,minimum_nights,number_of_reviews,last_review,reviews_per_month,"
        "calculated_host_listings_count,availability_365\n"
        "2539,Clean & quiet apt home by the park,2787,John,Brooklyn,Kensington,40.64749,-73.97237,"
        "Private room,149,1,9,2018-10-19,0.21,6,365\n"
        "2595,Skylit Midtown Castle,2845,Jennifer,Manhattan,Midtown,40.75362,-73.98377,"
        "Entire home/apt,225,1,45,2019-05-21,0.38,2,355\n"
    )
    return csv_text.encode("utf-8")


def _sample_enterprise_sales_csv_bytes():
    csv_text = (
        "Order_ID,Customer_Name,Email,Department,Net_Amount_INR,Quantity\n"
        "ORD-101,Alice,alice@corp.in,Sales,15000,3\n"
        "ORD-102,Bob,bob@corp.in,Marketing,22000,5\n"
    )
    return csv_text.encode("utf-8")


class Stage2BDomainIntegrationTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="edqi_stage2b_tester", password="TestPassword123!")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.rf_model = TrainedModel.objects.create(
            model_name="RF_v2.0.0_test_abnyc",
            version="2.0.0",
            algorithm="Random Forest",
            dataset_version="v3.0.0_ABNYC",
            status="ACTIVE",
            model_health="HEALTHY",
            accuracy=0.8172,
            f1_score=0.8026,
            feature_count=10,
            model_path=RF_MODEL_PATH,
            pipeline_path=AB_NYC_PIPELINE_PATH,
            supports_explainability=True,
            training_configuration={
                "classes": ["HIGH_QUALITY", "MEDIUM_QUALITY", "POOR_QUALITY"],
                "domain": "AB_NYC_2019",
            },
        )

    def test_domain_compatibility_rejects_partial_column_overlap(self):
        self.assertFalse(is_ab_nyc_compatible(["Order_ID", "name", "price"]))
        self.assertFalse(is_ab_nyc_compatible(["Order_ID", "Customer_Name", "Email", "Net_Amount_INR"]))
        # Missing even 1 of the 10 required raw columns must be rejected
        self.assertFalse(
            is_ab_nyc_compatible([
                "id", "name", "latitude", "longitude", "room_type",
                "price", "minimum_nights", "number_of_reviews", "availability_365",
            ])
        )
        self.assertTrue(
            is_ab_nyc_compatible([
                "id", "name", "latitude", "longitude", "room_type",
                "price", "minimum_nights", "number_of_reviews", "reviews_per_month",
                "calculated_host_listings_count", "availability_365",
            ])
        )

    def test_compatible_ab_nyc_inference_and_genuine_shap(self):
        upload = SimpleUploadedFile("ab_nyc_sample.csv", _sample_ab_nyc_csv_bytes(), content_type="text/csv")
        resp = self.client.post("/api/v1/edqi/assess/", {"file": upload}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        data = resp.data

        self.assertEqual(data["ml_classification_status"], "AVAILABLE")
        self.assertIn(data["overall_prediction"], ["HIGH_QUALITY", "MEDIUM_QUALITY", "POOR_QUALITY"])
        self.assertEqual(data["champion_model"], "RF_v2.0.0_test_abnyc")
        self.assertEqual(data["prediction_source"], "Random Forest")
        self.assertFalse(data["fallback_used"])

        # Genuine SHAP output
        self.assertEqual(data["shap_status"], "AVAILABLE")
        self.assertEqual(data["explainer_name"], "SHAP TreeExplainer")
        self.assertEqual(set(data["raw_shap_values"].keys()), set(EXPECTED_FEATURES))
        self.assertTrue(any(abs(v) > 0 for v in data["raw_shap_values"].values()))

        # Prediction-SHAP consistency in DB
        pred = PredictionHistory.objects.order_by("-created_at").first()
        rep = ExplainabilityReport.objects.filter(prediction=pred).first()
        self.assertIsNotNone(pred)
        self.assertIsNotNone(rep)
        self.assertEqual(pred.predicted_grade, data["overall_prediction"])
        self.assertEqual(rep.overall_prediction, pred.predicted_grade)
        self.assertEqual(rep.model_version, self.rf_model.version)
        self.assertEqual(rep.explainer_name, "SHAP TreeExplainer")
        self.assertEqual(rep.processing_trace.get("model_used"), self.rf_model.model_name)

    def test_unrelated_enterprise_dataset_skips_ab_nyc_models(self):
        upload = SimpleUploadedFile("enterprise_sales.csv", _sample_enterprise_sales_csv_bytes(), content_type="text/csv")
        resp = self.client.post("/api/v1/edqi/assess/", {"file": upload}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        data = resp.data

        self.assertEqual(data["ml_classification_status"], "NOT_APPLICABLE_DOMAIN_MISMATCH")
        self.assertEqual(data["shap_status"], "NOT_APPLICABLE")
        self.assertIn(data["anomaly_status"], {"AVAILABLE", "NOT_AVAILABLE", "NOT_APPLICABLE_DOMAIN_MISMATCH"})
        self.assertIsNone(data["champion_model"])
        self.assertIsNone(data["overall_prediction"])
        self.assertIsNone(data["is_anomaly"])
        self.assertIsNone(data["anomaly_score"])
        self.assertEqual(data["raw_shap_values"], {})
        self.assertGreater(data["overall_score"], 0.0)

    def test_incompatible_pipeline_triggers_honest_fallback(self):
        self.rf_model.pipeline_path = LEGACY_EDQI_PIPELINE_PATH
        self.rf_model.save()

        upload = SimpleUploadedFile("ab_nyc_sample.csv", _sample_ab_nyc_csv_bytes(), content_type="text/csv")
        resp = self.client.post("/api/v1/edqi/assess/", {"file": upload}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        data = resp.data

        self.assertEqual(data["ml_classification_status"], "FALLBACK")
        self.assertEqual(data["shap_status"], "UNAVAILABLE")
        self.assertTrue(data["fallback_used"])
        self.assertIsNone(data["champion_model"])
        self.assertEqual(data["prediction_source"], "Rule Engine")
        self.assertIn("Pipeline feature schema mismatch", data["fallback_reason"])

    def test_missing_model_artifact_reports_artifact_missing(self):
        self.rf_model.model_path = os.path.join(REPO_ROOT, "trained_models", "does_not_exist.joblib")
        self.rf_model.save()

        upload = SimpleUploadedFile("ab_nyc_sample.csv", _sample_ab_nyc_csv_bytes(), content_type="text/csv")
        resp = self.client.post("/api/v1/edqi/assess/", {"file": upload}, format="multipart")
        self.assertEqual(resp.status_code, 200)
        data = resp.data

        self.assertEqual(data["ml_classification_status"], "ARTIFACT MISSING")
        self.assertEqual(data["shap_status"], "NOT_APPLICABLE")
        self.assertIsNone(data["champion_model"])

    def test_registry_metadata_mismatch_triggers_fallback(self):
        self.rf_model.training_configuration = {}
        self.rf_model.save()

        features = {f: 1.0 for f in EXPECTED_FEATURES}
        res = PredictionService().predict_record_quality(0, features)
        self.assertTrue(res["fallback_used"])
        self.assertEqual(res["model_version"], "RULE_FALLBACK")
        self.assertIn("metadata mismatch", res["fallback_reason"])

    def test_isolation_forest_schema_mismatch_never_fabricates_false(self):
        TrainedModel.objects.create(
            model_name="ISO_v1.0.0_test_legacy",
            version="1.0.0",
            algorithm="Isolation Forest",
            dataset_version="v2.0.0",
            status="ACTIVE",
            model_health="HEALTHY",
            feature_count=10,
            model_path=ISO_MODEL_PATH,
            pipeline_path=LEGACY_EDQI_PIPELINE_PATH,
            supports_explainability=True,
            training_configuration={"domain": "EDQI_QUALITY_METRICS"},
        )
        features = {f: 1.0 for f in EXPECTED_FEATURES}
        res = PredictionService().predict_record_quality(0, features)
        self.assertFalse(res["fallback_used"])
        self.assertIn(res["predicted_grade"], ["HIGH_QUALITY", "MEDIUM_QUALITY", "POOR_QUALITY"])
        self.assertIsNone(res["is_anomaly"])
        self.assertIsNone(res["anomaly_score"])
        self.assertEqual(res["anomaly_status"], "NOT_APPLICABLE_SCHEMA_MISMATCH")

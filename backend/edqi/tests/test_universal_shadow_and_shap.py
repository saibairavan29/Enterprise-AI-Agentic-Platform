import json
import os
import shutil
import tempfile
from unittest.mock import patch

import numpy as np
import pandas as pd
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from sklearn.linear_model import LogisticRegression
from rest_framework.test import APIClient

from edqi.feature_engineering.universal.artifact_manager import (
    ExploratoryArtifactError,
    ExploratoryArtifactManager,
    MODEL_STATUS,
)
from edqi.feature_engineering.universal.schema import FEATURE_COLUMNS, SCHEMA_VERSION
from edqi.feature_engineering.universal.shadow_service import ShadowAssessmentService
from edqi.feature_engineering.universal.shap_service import UniversalShapExplainer


class UniversalShadowAndShapTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="shadow_tester", password="TestPassword123!")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)
        self.mgr = ExploratoryArtifactManager()
        self.shadow = ShadowAssessmentService(artifact_manager=self.mgr)
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _make_csv(self, name="sample.csv"):
        p = os.path.join(self.tmp.name, name)
        pd.DataFrame({
            "id": ["1", "2", "3", "4", "5", "6"],
            "amount": ["100", "200", "300", "400", "500", "600"],
            "transaction_date": ["2025-01-01", "2025-01-02", "2025-01-03", "2025-01-04", "2025-01-05", "2025-01-06"],
        }).to_csv(p, index=False)
        return p

    def test_01_artifact_persistence_and_integrity_checks(self):
        for key in ("task_a_rf", "task_b_rf", "task_b_dt"):
            bundle, meta = self.mgr.load_model(key)
            self.assertIn("imputer", bundle)
            self.assertIn("classifier", bundle)
            self.assertEqual(meta["schema_version"], SCHEMA_VERSION)
            self.assertEqual(meta["feature_columns"], FEATURE_COLUMNS)
            self.assertEqual(meta["status"], MODEL_STATUS)

        with self.assertRaises(ExploratoryArtifactError):
            self.mgr.load_model("../../untrusted_path")

        # Corrupted SHA check
        bad_dir = os.path.join(self.tmp.name, "bad_arts")
        os.makedirs(bad_dir, exist_ok=True)
        shutil.copy(os.path.join(self.mgr.artifact_dir, "task_a_rf_v1.0.0.joblib"), os.path.join(bad_dir, "task_a_rf_v1.0.0.joblib"))
        with open(os.path.join(self.mgr.artifact_dir, "task_a_rf_v1.0.0.meta.json"), "r", encoding="utf-8") as f:
            m = json.load(f)
        m["artifact_sha256"] = "0" * 64
        with open(os.path.join(bad_dir, "task_a_rf_v1.0.0.meta.json"), "w", encoding="utf-8") as f:
            json.dump(m, f)
        bad_mgr = ExploratoryArtifactManager(artifact_dir=bad_dir)
        with self.assertRaises(ExploratoryArtifactError):
            bad_mgr.load_model("task_a_rf")

        # Missing artifact
        empty_mgr = ExploratoryArtifactManager(artifact_dir=os.path.join(self.tmp.name, "empty_arts"))
        with self.assertRaises(ExploratoryArtifactError):
            empty_mgr.load_model("task_a_rf")

    def test_02_shap_task_a_and_task_b_reconstruction_and_unsupported(self):
        csv_path = self._make_csv()
        res_a = self.shadow.assess(csv_path, "sample.csv", explicit_format="CSV", enabled=True, include_shap=True)
        self.assertEqual(res_a["metadata"]["shadow_status"], "COMPLETED")
        self.assertEqual(res_a["data_quality_prediction"]["prediction_status"], "COMPLETED")
        self.assertEqual(res_a["extraction_quality_prediction"]["prediction_status"], "NOT_APPLICABLE")
        shap_a = res_a["shap_explanation"]
        self.assertEqual(shap_a["explanation_status"], "AVAILABLE")
        self.assertTrue(shap_a["reconstruction_verified"])
        self.assertLessEqual(shap_a["reconstruction_error"], 1e-4)

        pdf_payload = {"original_file": "r.pdf", "pages": 1, "text": "Receipt Total 42.50\n" * 15}
        res_b = self.shadow.assess(pdf_payload, "r.pdf", explicit_format="PDF", enabled=True, include_shap=True)
        self.assertEqual(res_b["extraction_quality_prediction"]["prediction_status"], "COMPLETED")
        self.assertEqual(res_b["data_quality_prediction"]["prediction_status"], "NOT_APPLICABLE")
        self.assertEqual(len(res_b["model_executions"]), 2)
        self.assertEqual({m["model_key"] for m in res_b["model_executions"]}, {"task_b_rf", "task_b_dt"})
        self.assertEqual(len(res_b["shap_explanations"]), 2)
        for sh in res_b["shap_explanations"]:
            self.assertEqual(sh["explanation_status"], "AVAILABLE")
            self.assertTrue(sh["reconstruction_verified"])
            self.assertLessEqual(sh["reconstruction_error"], 1e-4)

        # Unsupported model for TreeExplainer
        lr = LogisticRegression().fit(np.array([[0, 1], [1, 0]]), ["A", "B"])
        out_unsup = UniversalShapExplainer().explain(
            lr, np.array([[0, 1]]), ["f1", "f2"], {"f1": 0, "f2": 1}, "A", {"A": 0.5, "B": 0.5}, "lr_test", SCHEMA_VERSION
        )
        self.assertEqual(out_unsup["explanation_status"], "NOT_APPLICABLE")

    def test_03_shadow_isolation_and_failure_resilience(self):
        csv_path = self._make_csv("det.csv")
        with open(csv_path, "rb") as f:
            raw = f.read()

        # Baseline deterministic (shadow explicitly disabled)
        r_base = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("det.csv", raw, content_type="text/csv"), "enable_shadow": "false"},
            format="multipart",
        )
        self.assertEqual(r_base.status_code, 200)
        self.assertNotIn("exploratory_shadow", r_base.data)

        # Shadow enabled (without SHAP)
        r_shad = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("det.csv", raw, content_type="text/csv"), "enable_shadow": "true", "include_shadow_shap": "false"},
            format="multipart",
        )
        self.assertEqual(r_shad.status_code, 200)
        self.assertEqual(r_shad.data["overall_score"], r_base.data["overall_score"])
        self.assertEqual(r_shad.data["quality_grade"], r_base.data["quality_grade"])
        self.assertIn("exploratory_shadow", r_shad.data)
        self.assertEqual(r_shad.data["exploratory_shadow"]["shap_explanation"]["explanation_status"], "NOT_REQUESTED")

        # Dedicated shadow endpoint with extraction failure / model failure resilience
        with patch("edqi.feature_engineering.universal.shadow_service.ShadowAssessmentService.assess", side_effect=RuntimeError("boom")):
            r_err = self.client.post(
                "/api/v1/edqi/assess/",
                {"file": SimpleUploadedFile("det.csv", raw, content_type="text/csv"), "enable_shadow": "true"},
                format="multipart",
            )
            self.assertEqual(r_err.status_code, 200)
            self.assertEqual(r_err.data["overall_score"], r_base.data["overall_score"])
            self.assertEqual(r_err.data["exploratory_shadow"]["metadata"]["shadow_status"], "FAILED")

        # Dedicated exploratory-shadow endpoint with SHAP
        r_exp = self.client.post(
            "/api/v1/edqi/exploratory-shadow/",
            {"file": SimpleUploadedFile("det.csv", raw, content_type="text/csv"), "include_shap": "true"},
            format="multipart",
        )
        self.assertEqual(r_exp.status_code, 200)
        self.assertEqual(r_exp.data["shap_explanation"]["explanation_status"], "AVAILABLE")

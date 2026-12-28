import io
import pandas as pd
from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from edqi.calculators.quality_score import QualityScoreCalculator


class ScorecardDiagnosticIntegrityTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="p4_tester", password="TestPassword123!")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_01_dirty_sales_500_projection_status_and_provenance(self):
        rows = [{"Order_ID": f"ORD_{i}", "Product": "Item", "Unit_Price": "100.00", "Quantity": "2", "Total": "200.00", "Region": "North", "Order_Date": "2025-01-15"} for i in range(500)]
        rows[50]["Unit_Price"] = "-17848.82"  # Data index 51 (1-based), physical row 52, col G52
        csv_bytes = pd.DataFrame(rows).to_csv(index=False).encode("utf-8")

        resp = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("Dirty_Sales_Enterprise_500.csv", csv_bytes, content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["diagnostic_status"], "FINDINGS_AVAILABLE")
        recs = resp.data["recommendations"]
        self.assertTrue(len(recs) >= 1)
        r0 = recs[0]
        self.assertEqual(r0["projection_status"], "PROJECTION_REQUIRES_CORRECTION_VALUE")
        self.assertEqual(r0["exact_overall_score_impact"], 0.05)
        self.assertIn("Exact replacement value is not specified", r0["projection_assumptions"])

    def test_02_projection_with_known_replacement_value(self):
        imp = QualityScoreCalculator.calculate_repair_impact(
            current_dimension_scores={"completeness": 90.0, "validity": 95.0, "consistency": 100.0, "uniqueness": 100.0, "timeliness": 100.0},
            affected_dimension="Validity",
            dim_delta_single=5.0,
            issue_count=1,
            file_category="tabular",
        )
        self.assertEqual(imp["exact_overall_score_impact"], 1.25)
        self.assertGreater(imp["projected_overall_score"], imp["current_overall_score"])

    def test_03_png_sub_100_above_threshold_returns_no_actionable_findings(self):
        # 1769x1000 has pixel area ~85.4% of 1920x1080, width>=800, height>=600, aspect_ratio=1.77
        buf = io.BytesIO()
        Image.new("RGB", (1769, 1000), color=(240, 240, 240)).save(buf, format="PNG")
        resp = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("10_OCR_Operations_Notice.png", buf.getvalue(), content_type="image/png")},
            format="multipart",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["diagnostic_status"], "NO_ACTIONABLE_FINDINGS")
        self.assertEqual(resp.data["recommendations"], [])
        self.assertIn("aspect_ratio", resp.data["structural_stats"])
        self.assertIn("All evaluated quality checks passed remediation thresholds", resp.data["diagnostic_summary"])

        # Detail API preserves diagnostic_status & diagnostic_summary
        det = self.client.get(f"/api/v1/edqi/explanations/{resp.data['report_id']}/")
        self.assertEqual(det.status_code, 200)
        self.assertEqual(det.data["diagnostic_status"], "NO_ACTIONABLE_FINDINGS")

    def test_04_png_low_resolution_generates_finding(self):
        buf = io.BytesIO()
        Image.new("RGB", (400, 300), color=(200, 200, 200)).save(buf, format="PNG")
        resp = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("low_res.png", buf.getvalue(), content_type="image/png")},
            format="multipart",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["diagnostic_status"], "FINDINGS_AVAILABLE")
        self.assertTrue(len(resp.data["recommendations"]) >= 1)

    def test_05_txt_and_repeated_assessments_maintain_independent_history(self):
        txt_bytes = ("Enterprise operational guideline paragraph with sufficient words. " * 12).encode("utf-8")
        r1 = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("policy_sample.txt", txt_bytes, content_type="text/plain")},
            format="multipart",
        )
        r2 = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("policy_sample.txt", txt_bytes, content_type="text/plain")},
            format="multipart",
        )
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r2.status_code, 200)
        self.assertNotEqual(r1.data["report_id"], r2.data["report_id"])
        self.assertEqual(r1.data["overall_score"], r2.data["overall_score"])
        self.assertEqual(r1.data["diagnostic_status"], "NO_ACTIONABLE_FINDINGS")

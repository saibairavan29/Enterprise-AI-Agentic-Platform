import io
import os
from unittest.mock import patch

import docx
import openpyxl
import pandas as pd
from PIL import Image
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from repository.models import KnowledgeDocument, KnowledgeRecord


class P0UniversalMLAndStatusTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="p0_tester", password="TestPassword123!")
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _csv_bytes(self):
        return (
            "Order_ID,Product,Unit_Price,Quantity\n"
            "ORD-1,Widget,100,2\n"
            "ORD-2,Gadget,250,1\n"
        ).encode("utf-8")

    def _xlsx_bytes(self):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["Emp_ID", "Name", "Salary"])
        ws.append([1, "Alice", 50000])
        ws.append([2, "Bob", 60000])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def test_01_local_csv_reaches_universal_task_a_and_persists(self):
        resp = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("local_sales.csv", self._csv_bytes(), content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["overall_ml_status"], "APPLIED")
        sh = resp.data["exploratory_shadow"]
        self.assertEqual(sh["metadata"]["input_format"], "CSV")
        self.assertEqual(sh["model_executions"][0]["model_key"], "task_a_rf")
        self.assertEqual(sh["model_executions"][0]["execution_status"], "COMPLETED")
        self.assertEqual(sh["shap_explanation"]["explanation_status"], "AVAILABLE")
        self.assertTrue(sh["shap_explanation"]["reconstruction_verified"])

    def test_02_local_xlsx_reaches_universal_task_a(self):
        resp = self.client.post(
            "/api/v1/edqi/assess/",
            {
                "file": SimpleUploadedFile(
                    "local_emp.xlsx",
                    self._xlsx_bytes(),
                    content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            format="multipart",
        )
        self.assertEqual(resp.status_code, 200)
        sh = resp.data["exploratory_shadow"]
        self.assertEqual(sh["metadata"]["input_format"], "XLSX")
        self.assertEqual(sh["model_executions"][0]["model_key"], "task_a_rf")
        self.assertEqual(sh["model_executions"][0]["execution_status"], "COMPLETED")
        self.assertEqual(sh["shap_explanation"]["explanation_status"], "AVAILABLE")

    def test_03_repository_csv_reaches_universal_task_a(self):
        kdoc = KnowledgeDocument.objects.create(title="repo_sales.csv", owner=self.user, record_count=2)
        KnowledgeRecord.objects.create(knowledge_document=kdoc, canonical_data={"Order_ID": "1", "Amount": "100"})
        KnowledgeRecord.objects.create(knowledge_document=kdoc, canonical_data={"Order_ID": "2", "Amount": "200"})
        resp = self.client.post("/api/v1/edqi/assess/", {"document_id": str(kdoc.id), "source_type": "personal"}, format="json")
        self.assertEqual(resp.status_code, 200)
        sh = resp.data["exploratory_shadow"]
        self.assertEqual(sh["model_executions"][0]["model_key"], "task_a_rf")
        self.assertEqual(sh["model_executions"][0]["execution_status"], "COMPLETED")

    def test_04_repository_xlsx_reaches_universal_task_a(self):
        kdoc = KnowledgeDocument.objects.create(title="repo_emp.xlsx", owner=self.user, record_count=2)
        KnowledgeRecord.objects.create(knowledge_document=kdoc, canonical_data={"Emp_ID": "1", "Salary": "50000"})
        KnowledgeRecord.objects.create(knowledge_document=kdoc, canonical_data={"Emp_ID": "2", "Salary": "60000"})
        resp = self.client.post("/api/v1/edqi/assess/", {"document_id": str(kdoc.id), "source_type": "personal"}, format="json")
        self.assertEqual(resp.status_code, 200)
        sh = resp.data["exploratory_shadow"]
        self.assertEqual(sh["model_executions"][0]["model_key"], "task_a_rf")
        self.assertEqual(sh["model_executions"][0]["execution_status"], "COMPLETED")

    def test_05_csv_with_phase1_mismatch_reports_partially_applied(self):
        resp = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("Persons.csv", self._csv_bytes(), content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data["overall_ml_status"], "APPLIED")
        self.assertEqual(resp.data["exploratory_shadow"]["data_quality_prediction"]["prediction_status"], "COMPLETED")

    def test_06_task_a_success_with_shap_unavailable_preserves_prediction(self):
        with patch(
            "edqi.feature_engineering.universal.shap_service.UniversalShapExplainer.explain",
            return_value={"explanation_status": "UNAVAILABLE", "reason": "Mock SHAP unavailable"},
        ):
            resp = self.client.post(
                "/api/v1/edqi/assess/",
                {"file": SimpleUploadedFile("no_shap.csv", self._csv_bytes(), content_type="text/csv")},
                format="multipart",
            )
        self.assertEqual(resp.status_code, 200)
        sh = resp.data["exploratory_shadow"]
        self.assertEqual(sh["model_executions"][0]["execution_status"], "COMPLETED")
        self.assertEqual(sh["shap_explanation"]["explanation_status"], "UNAVAILABLE")

    def test_07_txt_routes_to_task_b_rf_and_dt(self):
        txt_bytes = ("2025-01-01 10:00:00 INFO System healthy\n" * 20).encode("utf-8")
        resp = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("sys.txt", txt_bytes, content_type="text/plain")},
            format="multipart",
        )
        self.assertEqual(resp.status_code, 200)
        sh = resp.data["exploratory_shadow"]
        self.assertEqual({m["model_key"] for m in sh["model_executions"]}, {"task_b_rf", "task_b_dt"})
        self.assertEqual(len(sh["shap_explanations"]), 2)

    def test_08_docx_and_png_remain_not_applicable_for_exploratory_ml(self):
        d = docx.Document()
        d.add_paragraph("Enterprise policy document content for testing.")
        dbuf = io.BytesIO()
        d.save(dbuf)
        r_doc = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("p.docx", dbuf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            format="multipart",
        )
        self.assertEqual(r_doc.status_code, 200)
        self.assertEqual(r_doc.data["exploratory_shadow"]["metadata"]["shadow_status"], "NOT_APPLICABLE")

        pbuf = io.BytesIO()
        Image.new("RGB", (900, 700), color=(240, 240, 240)).save(pbuf, format="PNG")
        r_png = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("n.png", pbuf.getvalue(), content_type="image/png")},
            format="multipart",
        )
        self.assertEqual(r_png.status_code, 200)
        self.assertEqual(r_png.data["exploratory_shadow"]["metadata"]["shadow_status"], "NOT_APPLICABLE")

    def test_09_historical_detail_restores_persisted_universal_ml_and_shap(self):
        r = self.client.post(
            "/api/v1/edqi/assess/",
            {"file": SimpleUploadedFile("hist.csv", self._csv_bytes(), content_type="text/csv")},
            format="multipart",
        )
        self.assertEqual(r.status_code, 200)
        det = self.client.get(f"/api/v1/edqi/explanations/{r.data['report_id']}/")
        self.assertEqual(det.status_code, 200)
        self.assertEqual(det.data["overall_ml_status"], "APPLIED")
        self.assertEqual(det.data["exploratory_shadow"]["model_executions"][0]["execution_status"], "COMPLETED")
        self.assertEqual(det.data["exploratory_shadow"]["shap_explanation"]["explanation_status"], "AVAILABLE")

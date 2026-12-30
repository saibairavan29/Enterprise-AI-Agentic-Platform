from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from edqi.explainability.models import ExplainabilityReport
from edqi.models import EnterpriseDataQualityReport
from repository.models import KnowledgeDocument, KnowledgeRecord, RepositoryFolder

User = get_user_model()


class TestEDQIResolveRecommendation(TestCase):
    def setUp(self):
        self.user_a = User.objects.create_user(username="edqi_res_a", email="resa@edqi.local", password="Pass1234!")
        self.user_b = User.objects.create_user(username="edqi_res_b", email="resb@edqi.local", password="Pass1234!")
        self.client_a = APIClient()
        self.client_a.force_authenticate(user=self.user_a)
        self.client_b = APIClient()
        self.client_b.force_authenticate(user=self.user_b)

    def _create_dirty_personal_report(self):
        folder = RepositoryFolder.objects.create(name="personal", repository_type="personal", owner=self.user_a)
        doc = KnowledgeDocument.objects.create(
            title="dirty_res.csv",
            owner=self.user_a,
            folder=folder,
            logical_path="personal/dirty_res.csv",
            record_count=2,
        )
        kr = KnowledgeRecord.objects.create(
            knowledge_document=doc,
            canonical_data={"Order_ID": "1", "Email": "bad-email", "Amount": ""},
        )
        resp = self.client_a.post(
            "/api/v1/edqi/assess/",
            {"document_id": str(doc.id), "source_type": "personal"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        return resp.data, doc, kr

    def test_01_resolve_persists_survives_refresh_and_preserves_assessed_score(self):
        data, doc, kr = self._create_dirty_personal_report()
        report_id = data["report_id"]
        recs = data.get("recommendations") or []
        self.assertGreaterEqual(len(recs), 1)
        assessed_score = float(data["overall_score"])

        # Resolve index 0
        res = self.client_a.post(
            f"/api/v1/edqi/explanations/{report_id}/resolve-recommendation/",
            {"recommendation_index": 0},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["resolved_recommendations"], [0])
        self.assertFalse(res.data["already_resolved"])
        self.assertEqual(res.data["assessed_score"], assessed_score)

        # Verify DB persistence without altering EnterpriseDataQualityReport or KnowledgeRecord
        rep_obj = ExplainabilityReport.objects.get(report_id=report_id)
        self.assertEqual(rep_obj.processing_trace.get("resolved_recommendations"), [0])
        self.assertEqual(float(rep_obj.processing_trace.get("overall_score")), assessed_score)

        q_rep = EnterpriseDataQualityReport.objects.filter(knowledge_record=kr).first()
        if q_rep is not None:
            self.assertEqual(float(q_rep.overall_quality_score), assessed_score)

        kr.refresh_from_db()
        self.assertEqual(kr.canonical_data["Email"], "bad-email")

        # Verify retrieval / refresh restores resolved state and unchanged assessed score
        det = self.client_a.get(f"/api/v1/edqi/explanations/{report_id}/")
        self.assertEqual(det.status_code, 200)
        self.assertEqual(det.data["resolved_recommendations"], [0])
        self.assertEqual(float(det.data["overall_score"]), assessed_score)
        self.assertEqual(len(det.data["recommendations"]), len(recs))

    def test_02_idempotent_repeated_resolution(self):
        data, _, _ = self._create_dirty_personal_report()
        report_id = data["report_id"]

        r1 = self.client_a.post(
            f"/api/v1/edqi/explanations/{report_id}/resolve-recommendation/",
            {"recommendation_index": 0},
            format="json",
        )
        self.assertEqual(r1.status_code, 200)
        self.assertFalse(r1.data["already_resolved"])

        r2 = self.client_a.post(
            f"/api/v1/edqi/explanations/{report_id}/resolve-recommendation/",
            {"recommendation_index": 0},
            format="json",
        )
        self.assertEqual(r2.status_code, 200)
        self.assertTrue(r2.data["already_resolved"])
        self.assertEqual(r2.data["resolved_recommendations"], [0])

    def test_03_invalid_recommendation_indices_return_400(self):
        data, _, _ = self._create_dirty_personal_report()
        report_id = data["report_id"]
        recs_len = len(data.get("recommendations") or [])

        for bad_payload in [
            {},
            {"recommendation_index": True},
            {"recommendation_index": "abc"},
            {"recommendation_index": -1},
            {"recommendation_index": recs_len + 5},
        ]:
            res = self.client_a.post(
                f"/api/v1/edqi/explanations/{report_id}/resolve-recommendation/",
                bad_payload,
                format="json",
            )
            self.assertEqual(res.status_code, 400, msg=f"Payload {bad_payload} should return 400")

    def test_04_unauthorized_user_receives_404(self):
        data, _, _ = self._create_dirty_personal_report()
        report_id = data["report_id"]

        res = self.client_b.post(
            f"/api/v1/edqi/explanations/{report_id}/resolve-recommendation/",
            {"recommendation_index": 0},
            format="json",
        )
        self.assertEqual(res.status_code, 404)

        rep_obj = ExplainabilityReport.objects.get(report_id=report_id)
        self.assertNotIn("resolved_recommendations", rep_obj.processing_trace or {})

    def test_05_team_repository_report_resolution_and_prediction_uuid_lookup(self):
        team_folder = RepositoryFolder.objects.create(name="team", repository_type="team", owner=self.user_a)
        t_doc = KnowledgeDocument.objects.create(
            title="Dirty_Sales_Enterprise.xlsx",
            owner=self.user_a,
            folder=team_folder,
            logical_path="team/Dirty_Sales_Enterprise.xlsx",
            record_count=2,
        )
        KnowledgeRecord.objects.create(
            knowledge_document=t_doc,
            canonical_data={"Order_ID": "1", "Email": "bad-email", "Amount": ""},
        )
        KnowledgeRecord.objects.create(
            knowledge_document=t_doc,
            canonical_data={"Order_ID": "2", "Email": "ok@corp.in", "Amount": "100"},
        )
        resp = self.client_a.post(
            "/api/v1/edqi/assess/",
            {"document_id": str(t_doc.id), "source_type": "team"},
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        report_id = resp.data["report_id"]
        prediction_uuid = resp.data["prediction_id"]
        assessed_score = float(resp.data["overall_score"])

        # Authorized team member (user_b) can resolve using report_id
        res = self.client_b.post(
            f"/api/v1/edqi/explanations/{report_id}/resolve-recommendation/",
            {"recommendation_index": 0},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["resolved_recommendations"], [0])
        self.assertEqual(res.data["assessed_score"], assessed_score)

        # Also works when invoked with PredictionHistory.prediction_id UUID (no ValueError)
        res_pred = self.client_b.post(
            f"/api/v1/edqi/explanations/{prediction_uuid}/resolve-recommendation/",
            {"recommendation_index": 0},
            format="json",
        )
        self.assertEqual(res_pred.status_code, 200)
        self.assertTrue(res_pred.data["already_resolved"])

        # Unauthenticated user is rejected (401/403)
        anon = APIClient()
        self.assertIn(
            anon.post(
                f"/api/v1/edqi/explanations/{report_id}/resolve-recommendation/",
                {"recommendation_index": 0},
                format="json",
            ).status_code,
            (401, 403),
        )

        # Persists on detail retrieval
        det = self.client_b.get(f"/api/v1/edqi/explanations/{report_id}/")
        self.assertEqual(det.status_code, 200)
        self.assertEqual(det.data["resolved_recommendations"], [0])
        self.assertEqual(float(det.data["overall_score"]), assessed_score)

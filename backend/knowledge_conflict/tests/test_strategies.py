from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile

from ingestion.models import Document
from repository.models import KnowledgeDocument, KnowledgeDocumentVersion, KnowledgeRecord
from ..registry.strategy_registry import StrategyRegistry
from ..candidates.strategies import (
    SameVersionStrategy,
    SameEntityTypeStrategy,
    SameDepartmentStrategy,
    SameTitleStrategy,
    SimilarityWindowStrategy
)

User = get_user_model()

class StrategiesTests(TestCase):
    """
    Test suite validating candidate pair generations across the 5 configured strategies.
    """
    def setUp(self):
        self.user = User.objects.create_user(username="strat_tester", email="strat_tester@example.com", password="Password123")
        self.txt_file = SimpleUploadedFile("mock.txt", b"Mock content.")
        
        self.raw_doc = Document.objects.create(
            uploaded_by=self.user,
            file=self.txt_file,
            file_hash="hash001",
            original_name="mock.txt",
            file_size=10,
            mime_type="text/plain",
            parser_type="TEXT"
        )
        
        # Document 1 (v2)
        self.doc1 = KnowledgeDocument.objects.create(
            source_document=self.raw_doc,
            title="Standard Operations Procedure",
            current_version=2,
            repository_status="ACTIVE",
            raw_content="Active operational procedures content."
        )
        
        # Versions for Document 1
        self.v1 = KnowledgeDocumentVersion.objects.create(
            knowledge_document=self.doc1,
            version=1,
            raw_content="Version 1 operational procedures context."
        )
        self.v2 = KnowledgeDocumentVersion.objects.create(
            knowledge_document=self.doc1,
            version=2,
            raw_content="Version 2 operational procedures mismatch."
        )
        
        # Document 2 (Same Title, different doc reference to compare)
        self.doc2 = KnowledgeDocument.objects.create(
            title="Standard Operations Procedure",
            current_version=1,
            repository_status="ACTIVE",
            raw_content="Different operational procedures details."
        )
        
        # Records with entity types, departments, and salaries
        self.rec1 = KnowledgeRecord.objects.create(
            knowledge_document=self.doc1,
            entity_type="Staff",
            canonical_data={"employee_id": "E1", "department": "HR", "salary": 4500.0}
        )
        
        self.rec2 = KnowledgeRecord.objects.create(
            knowledge_document=self.doc2,
            entity_type="Staff",
            canonical_data={"employee_id": "E1", "department": "HR", "salary": 4800.0}
        )
        
        self.rec3 = KnowledgeRecord.objects.create(
            knowledge_document=self.doc2,
            entity_type="Staff",
            canonical_data={"employee_id": "E3", "department": "Finance", "salary": 6500.0}
        )

        # Mock segment dictionaries
        self.segments = [
            {
                "segment_id": f"rec-{self.rec1.id}-full",
                "text": "Entity Type: Staff | employee_id: E1 | department: HR | salary: 4500.0",
                "type": "record",
                "page": None,
                "section": "Structured Record",
                "metadata": {"record_id": str(self.rec1.id), "entity_type": "Staff"}
            },
            {
                "segment_id": f"rec-{self.rec2.id}-full",
                "text": "Entity Type: Staff | employee_id: E1 | department: HR | salary: 4800.0",
                "type": "record",
                "page": None,
                "section": "Structured Record",
                "metadata": {"record_id": str(self.rec2.id), "entity_type": "Staff"}
            },
            {
                "segment_id": f"rec-{self.rec3.id}-full",
                "text": "Entity Type: Staff | employee_id: E3 | department: Finance | salary: 6500.0",
                "type": "record",
                "page": None,
                "section": "Structured Record",
                "metadata": {"record_id": str(self.rec3.id), "entity_type": "Staff"}
            },
            {
                "segment_id": f"{self.doc1.id}-para-1",
                "text": "Active operational procedures content.",
                "type": "paragraph",
                "page": 1,
                "section": "Main",
                "metadata": {}
            },
            {
                "segment_id": f"{self.doc2.id}-para-1",
                "text": "Different operational procedures details.",
                "type": "paragraph",
                "page": 1,
                "section": "Main",
                "metadata": {}
            }
        ]

    def test_same_version_strategy(self):
        strategy = SameVersionStrategy({"confidence": 100})
        pairs = strategy.generate_pairs([self.doc1], [], [])
        
        self.assertEqual(len(pairs), 2)
        self.assertEqual(pairs[0]["strategy_used"], "SameVersionStrategy")
        self.assertEqual(pairs[0]["source_segment_id"], f"{self.doc1.id}-v1-para-1")
        self.assertEqual(pairs[0]["target_segment_id"], f"{self.doc1.id}-v2-para-1")
        self.assertEqual(pairs[1]["source_segment_id"], f"{self.doc1.id}-v1-para-1-sent-1")
        self.assertEqual(pairs[1]["target_segment_id"], f"{self.doc1.id}-v2-para-1-sent-1")
        self.assertEqual(pairs[0]["strategy_confidence"], 100)

    def test_same_entity_type_strategy(self):
        strategy = SameEntityTypeStrategy({"confidence": 90})
        pairs = strategy.generate_pairs([], [self.rec1, self.rec2, self.rec3], self.segments)
        
        # Only (rec1, rec2) pairs now since E1 == E1. rec3 (E3) is skipped.
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["strategy_used"], "SameEntityTypeStrategy")
        self.assertEqual(pairs[0]["entity_type"], "Staff")

    def test_same_department_strategy(self):
        strategy = SameDepartmentStrategy({"confidence": 90})
        pairs = strategy.generate_pairs([], [self.rec1, self.rec2, self.rec3], self.segments)
        
        # Only rec1 and rec2 are in department HR and have same employee_id E1
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["strategy_used"], "SameDepartmentStrategy")
        self.assertEqual(pairs[0]["metadata"]["department"], "HR")

    def test_same_title_strategy(self):
        strategy = SameTitleStrategy({"confidence": 75})
        pairs = strategy.generate_pairs([self.doc1, self.doc2], [], self.segments)
        
        # doc1 and doc2 share the same title "Standard Operations Procedure"
        # Pairs their paragraphs (doc1-para-1 vs doc2-para-1)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["strategy_used"], "SameTitleStrategy")

    def test_similarity_window_strategy(self):
        strategy = SimilarityWindowStrategy({"confidence": 60, "numeric_fields": {"salary": {"window": 1000.0}}})
        pairs = strategy.generate_pairs([], [self.rec1, self.rec2, self.rec3], self.segments)
        
        # rec1 ($4500) vs rec2 ($4800) diff is $300 (<= 1000 window). rec3 is $6500 (out of window).
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["strategy_used"], "SimilarityWindowStrategy")
        self.assertEqual(pairs[0]["metadata"]["difference"], 300.0)

    def test_different_employee_ids_prevent_pairing(self):
        strategy = SameEntityTypeStrategy({"confidence": 90})
        # Try pairing E1 (rec1) with E3 (rec3)
        test_segs = [s for s in self.segments if s["metadata"].get("record_id") in [str(self.rec1.id), str(self.rec3.id)]]
        pairs = strategy.generate_pairs([], [self.rec1, self.rec3], test_segs)
        self.assertEqual(len(pairs), 0)

    def test_universal_cross_check_record_mapping_and_token_blocking(self):
        from knowledge_conflict.candidates.strategies import UniversalCrossCheckStrategy
        strategy = UniversalCrossCheckStrategy()
        segs = [
            {
                "segment_id": f"rec-{self.rec1.id}-full",
                "text": "Employee E1 HR salary 4500",
                "metadata": {"record_id": self.rec1.id, "document_id": str(self.doc1.id)},
            },
            {
                "segment_id": f"rec-{self.rec3.id}-full",
                "text": "Employee E3 Engineering salary 6500",
                "metadata": {"record_id": self.rec3.id, "document_id": str(self.doc2.id)},
            },
            {
                "segment_id": f"{self.doc1.id}-p1",
                "text": "Enterprise remote work compliance policy requires annual security training.",
                "page": 1,
                "section": "Policy",
                "metadata": {"document_id": str(self.doc1.id)},
            },
            {
                "segment_id": f"{self.doc2.id}-p1",
                "text": "Enterprise remote work compliance policy prohibits annual security exceptions.",
                "page": 2,
                "section": "Policy",
                "metadata": {"document_id": str(self.doc2.id)},
            },
        ]
        pairs = strategy.generate_pairs([self.doc1, self.doc2], [self.rec1, self.rec3], segs)
        doc_pairs = [p for p in pairs if p.get("entity_type") == "DocumentCrossCheck"]
        rec_pairs = [p for p in pairs if p.get("entity_type") == "Generic"]
        self.assertEqual(len(doc_pairs), 1)
        self.assertEqual(len(rec_pairs), 1)
        self.assertEqual(rec_pairs[0]["source_segment_id"], f"rec-{self.rec1.id}-full")
        self.assertEqual(rec_pairs[0]["target_segment_id"], f"rec-{self.rec3.id}-full")

    def test_ekcd_incremental_invalidation(self):
        from knowledge_conflict.services.orchestration import CandidateOrchestrationService
        from knowledge_conflict.models import KnowledgeCandidate
        KnowledgeCandidate.objects.create(
            batch_id="b-inc",
            source_document_id=str(self.doc1.id),
            target_document_id=str(self.doc2.id),
            source_segment_id="s1",
            target_segment_id="s2",
            source_text="a",
            target_text="b",
            strategy_used="SameTitleStrategy",
            strategy_confidence=85,
            candidate_hash="h-inc-1",
        )
        res = CandidateOrchestrationService().invalidate_document_conflicts(self.doc1.id)
        self.assertEqual(res["candidates_invalidated"], 1)
        self.assertEqual(KnowledgeCandidate.objects.filter(batch_id="b-inc").count(), 0)

    def test_ekcd_exhaustive_equivalence_document_level(self):
        from knowledge_conflict.candidates.strategies import UniversalCrossCheckStrategy
        from knowledge_conflict.preprocessors.normalizer import TextNormalizer
        segs = [
            {"segment_id": f"{self.doc1.id}-s1", "text": "Quarterly revenue compliance audit requires verified financial disclosures.", "page": 1, "section": "S1", "metadata": {"document_id": str(self.doc1.id)}},
            {"segment_id": f"{self.doc2.id}-s1", "text": "Quarterly revenue compliance audit prohibits unverified financial disclosures.", "page": 2, "section": "S2", "metadata": {"document_id": str(self.doc2.id)}},
            {"segment_id": f"{self.doc1.id}-s2", "text": "Unrelated cafeteria lunch menu for Tuesday.", "page": 3, "section": "S3", "metadata": {"document_id": str(self.doc1.id)}},
        ]
        opt_pairs = UniversalCrossCheckStrategy().generate_pairs([self.doc1, self.doc2], [], segs)
        opt_set = {(p["source_segment_id"], p["target_segment_id"]) for p in opt_pairs}

        # Exhaustive reference over identical rules
        ref_set = set()
        for i in range(len(segs)):
            for j in range(i + 1, len(segs)):
                s1, s2 = segs[i], segs[j]
                if s1["metadata"]["document_id"] == s2["metadata"]["document_id"]:
                    continue
                t1 = set(TextNormalizer.extract_key_tokens(s1["text"]))
                t2 = set(TextNormalizer.extract_key_tokens(s2["text"]))
                common = t1.intersection(t2)
                ratio = len(common) / float(max(1, min(len(t1), len(t2))))
                if ratio >= 0.25 and len(common) >= 2:
                    ref_set.add((s1["segment_id"], s2["segment_id"]))
        self.assertEqual(opt_set, ref_set)

    def test_ekcd_repository_list_by_document_and_strategy_failure_status(self):
        from unittest.mock import patch
        from knowledge_conflict.repositories.candidate_repository import CandidateRepository
        from knowledge_conflict.services.orchestration import CandidateOrchestrationService
        from knowledge_conflict.models import KnowledgeCandidate

        KnowledgeCandidate.objects.create(
            batch_id="b-repo",
            source_document_id=str(self.doc1.id),
            target_document_id=str(self.doc2.id),
            source_segment_id="s1",
            target_segment_id="s2",
            source_text="a",
            target_text="b",
            strategy_used="SameTitleStrategy",
            strategy_confidence=85,
            candidate_hash="h-repo-1",
        )
        found = CandidateRepository().list_by_document(self.doc1.id)
        self.assertEqual(len(found), 1)

        with patch("knowledge_conflict.candidates.strategies.SameTitleStrategy.generate_pairs", side_effect=RuntimeError("boom")):
            report = CandidateOrchestrationService().generate_candidates(reset_cursor=True)
            self.assertEqual(report["generation_status"], "PARTIAL")
            failed = [s for s in report["strategy_statuses"] if s["status"] == "FAILED"]
            self.assertTrue(len(failed) >= 1)

    def test_ekcd_cross_batch_record_pairing_and_non_repeated_docs(self):
        from knowledge_conflict.candidates.strategies import UniversalCrossCheckStrategy
        strategy = UniversalCrossCheckStrategy()
        segs = [
            {
                "segment_id": f"{self.doc1.id}-p1",
                "text": "Enterprise remote work compliance policy allows annual security exceptions.",
                "page": 1,
                "section": "Policy",
                "metadata": {"document_id": str(self.doc1.id)},
            },
            {
                "segment_id": f"{self.doc2.id}-p1",
                "text": "Enterprise remote work compliance policy prohibits annual security exceptions.",
                "page": 2,
                "section": "Policy",
                "metadata": {"document_id": str(self.doc2.id)},
            },
            {
                "segment_id": f"rec-{self.rec1.id}-full",
                "text": "Employee EMP100 Alice in Engineering has salary 120000.",
                "metadata": {"record_id": self.rec1.id, "document_id": str(self.doc1.id)},
            },
            {
                "segment_id": f"rec-{self.rec3.id}-full",
                "text": "Employee EMP100 Alice in Engineering has salary 145000.",
                "metadata": {"record_id": self.rec3.id, "document_id": str(self.doc2.id)},
            },
        ]
        # Page 0 with batch_size=1: rec1 is at index 0, rec3 is at index 1 (outside batch slice)
        page0_pairs = strategy.generate_pairs(
            [self.doc1, self.doc2], [self.rec1, self.rec3], segs,
            include_documents=False, include_records=True,
            record_offset=0, record_batch_size=1,
        )
        self.assertEqual(len([p for p in page0_pairs if p.get("entity_type") == "DocumentCrossCheck"]), 0)
        rec_pairs = [p for p in page0_pairs if p.get("entity_type") == "Generic"]
        self.assertEqual(len(rec_pairs), 1)
        self.assertEqual(
            {rec_pairs[0]["source_segment_id"], rec_pairs[0]["target_segment_id"]},
            {f"rec-{self.rec1.id}-full", f"rec-{self.rec3.id}-full"},
        )

        # Exhaustive paginated union across all pages (batch_size=1) must have 0 missing and 0 duplicate unordered pairs
        page1_pairs = strategy.generate_pairs(
            [self.doc1, self.doc2], [self.rec1, self.rec3], segs,
            include_documents=False, include_records=True,
            record_offset=1, record_batch_size=1,
        )
        all_rec_pairs = rec_pairs + [p for p in page1_pairs if p.get("entity_type") == "Generic"]
        unordered = [tuple(sorted([p["source_segment_id"], p["target_segment_id"]])) for p in all_rec_pairs]
        self.assertEqual(len(unordered), len(set(unordered)))
        self.assertEqual(set(unordered), {tuple(sorted([f"rec-{self.rec1.id}-full", f"rec-{self.rec3.id}-full"]))})

    def test_ekcd_cursor_no_advance_on_partial_failure_and_lock_safety(self):
        import threading
        from unittest.mock import patch
        from knowledge_conflict.services.orchestration import CandidateOrchestrationService

        svc = CandidateOrchestrationService()
        svc._write_cursor(0)
        with patch("knowledge_conflict.candidates.strategies.SameTitleStrategy.generate_pairs", side_effect=RuntimeError("boom")):
            report = svc.generate_candidates(reset_cursor=False)
            self.assertEqual(report["generation_status"], "PARTIAL")
            self.assertEqual(svc._read_cursor(), 0)

        # Clean run completes and resets cursor to None when has_more=False
        report_ok = svc.generate_candidates(reset_cursor=False)
        self.assertEqual(report_ok["generation_status"], "COMPLETE")
        self.assertFalse(report_ok.get("has_more"))
        self.assertIsNone(svc._read_cursor())

        # Concurrent cursor read/write under _CURSOR_LOCK
        errors = []
        def worker(val):
            try:
                for i in range(10):
                    svc._write_cursor(val + i)
                    _ = svc._read_cursor()
            except Exception as exc:
                errors.append(exc)
        threads = [threading.Thread(target=worker, args=(k * 100,)) for k in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])

    def test_batch_detection_across_multiple_batches_and_idempotency(self):
        from knowledge_conflict.models import KnowledgeCandidate, KnowledgeConflict
        from knowledge_conflict.detection.services.orchestration import ConflictDetectionOrchestrator

        cands = []
        for i in range(5):
            cands.append(
                KnowledgeCandidate.objects.create(
                    batch_id="b-multi",
                    source_document=self.doc1,
                    target_document=self.doc2,
                    source_segment_id=f"seg-a-{i}",
                    target_segment_id=f"seg-b-{i}",
                    source_text=f"Policy {i} allows remote work for staff.",
                    target_text=f"Policy {i} prohibits remote work for staff.",
                    strategy_used="SameTitleStrategy",
                    strategy_confidence=85,
                    candidate_hash=f"hash-multi-{i}",
                    status="GENERATED",
                )
            )
        orch = ConflictDetectionOrchestrator()
        report = orch.run_detection(batch_size=2)
        self.assertEqual(report["batches_processed"], 3)
        self.assertEqual(report["processed_candidates"], 5)
        self.assertEqual(
            KnowledgeCandidate.objects.filter(batch_id="b-multi", status="PROCESSED").count(),
            5,
        )
        initial_conflicts = KnowledgeConflict.objects.filter(knowledge_candidate__in=cands).count()
        self.assertGreaterEqual(initial_conflicts, 1)

        # Re-queuing the same candidate must not create duplicate KnowledgeConflict rows
        c0 = cands[0]
        c0.status = "GENERATED"
        c0.save(update_fields=["status"])
        orch.run_detection(batch_size=2)
        self.assertEqual(
            KnowledgeConflict.objects.filter(knowledge_candidate__in=cands).count(),
            initial_conflicts,
        )

    def test_incremental_scan_reuse_modify_config_resume_and_concurrency(self):
        from unittest.mock import patch
        from knowledge_conflict.models import ConflictScanRun, KnowledgeCandidate
        from knowledge_conflict.services.scan_service import IncrementalConflictScanService, _SCAN_LOCK

        svc = IncrementalConflictScanService()

        # 1. First scan creates COMPLETED scan run
        r1 = svc.execute_incremental_scan(batch_size=2)
        self.assertEqual(r1["scan_status"], "COMPLETED")
        self.assertFalse(r1["reused_previous_scan"])
        self.assertEqual(ConflictScanRun.objects.filter(status="COMPLETED").count(), 1)

        # 2. Unchanged second scan reuses persisted results without running detection
        with patch("knowledge_conflict.detection.services.orchestration.ConflictDetectionOrchestrator.run_detection") as mock_det:
            r2 = svc.execute_incremental_scan(batch_size=2)
            mock_det.assert_not_called()
        self.assertEqual(r2["scan_status"], "REUSED")
        self.assertTrue(r2["reused_previous_scan"])
        self.assertEqual(r2["candidates_generated"], 0)

        # 3. Document modification invalidates fingerprint & triggers rescan
        self.doc1.raw_content = "Updated enterprise remote work policy requires office attendance."
        self.doc1.save()
        r3 = svc.execute_incremental_scan(batch_size=2)
        self.assertEqual(r3["scan_status"], "COMPLETED")
        self.assertFalse(r3["reused_previous_scan"])

        # 4. Resumable PARTIAL scan (max_batches=1, then resume)
        for i in range(4):
            KnowledgeCandidate.objects.create(
                batch_id="b-resume",
                source_document=self.doc1,
                target_document=self.doc2,
                source_segment_id=f"res-a-{i}",
                target_segment_id=f"res-b-{i}",
                source_text="Alpha compliance rule.",
                target_text="Alpha compliance exception.",
                strategy_used="SameTitleStrategy",
                strategy_confidence=85,
                candidate_hash=f"hash-res-{i}",
                status="GENERATED",
            )
        r_part = svc.execute_incremental_scan(batch_size=2, max_batches=1)
        self.assertEqual(r_part["scan_status"], "PARTIAL")
        self.assertEqual(r_part["batches_processed"], 1)

        r_resumed = svc.execute_incremental_scan(batch_size=2)
        self.assertEqual(r_resumed["scan_status"], "COMPLETED")
        self.assertEqual(KnowledgeCandidate.objects.filter(batch_id="b-resume", status="PROCESSED").count(), 4)

        # 5. Concurrency guard returns ALREADY_RUNNING when lock is held
        _SCAN_LOCK.acquire()
        try:
            r_busy = svc.execute_incremental_scan(batch_size=2)
            self.assertEqual(r_busy["scan_status"], "ALREADY_RUNNING")
        finally:
            _SCAN_LOCK.release()

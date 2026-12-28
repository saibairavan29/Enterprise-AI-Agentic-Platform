import uuid
import time
import logging
import threading
from datetime import datetime
from django.db import transaction

_CURSOR_LOCK = threading.Lock()

from ..rules.rules_loader import RulesLoader
from ..validators.validator import CandidateValidator
from ..extractors.document_extractor import DocumentExtractor
from ..extractors.record_extractor import RecordExtractor
from ..preprocessors.normalizer import TextNormalizer
from ..preprocessors.segmenter import RegexSegmenter
from ..registry.strategy_registry import StrategyRegistry
from ..utils.deduplicator import CandidateDeduplicator
from ..builders.candidate_builder import CandidateBuilder
from ..repositories.candidate_repository import CandidateRepository

from repository.repositories.document_repository import DocumentRepository
from repository.repositories.record_repository import RecordRepository
from repository.models import KnowledgeRecord

logger = logging.getLogger('enterprise')

class CandidateOrchestrationService:
    """
    Orchestration service coordinating text extraction, segmentation,
    dynamic pairing strategies, deduplication, and persistence of comparison candidates.
    """
    def __init__(self):
        self.doc_repo = DocumentRepository()
        self.rec_repo = RecordRepository()
        self.candidate_repo = CandidateRepository()
        self.doc_extractor = DocumentExtractor()
        self.rec_extractor = RecordExtractor()
        self.normalizer = TextNormalizer()
        self.segmenter = RegexSegmenter()
        
        # Force strategies registration dynamically
        try:
            import knowledge_conflict.candidates.strategies
        except ImportError:
            pass

    def invalidate_document_conflicts(self, document_id) -> dict:
        """
        Invalidate conflicts and candidates referencing a modified or deleted document,
        preserving unaffected conflict results.
        """
        from django.db.models import Q
        from ..models import KnowledgeConflict, KnowledgeCandidate
        doc_id_str = str(document_id)
        deleted_conflicts, _ = KnowledgeConflict.objects.filter(
            Q(source_document_id=doc_id_str) | Q(target_document_id=doc_id_str)
        ).delete()
        deleted_candidates, _ = KnowledgeCandidate.objects.filter(
            Q(source_document_id=doc_id_str) | Q(target_document_id=doc_id_str)
        ).delete()
        return {
            "document_id": doc_id_str,
            "conflicts_invalidated": deleted_conflicts,
            "candidates_invalidated": deleted_candidates,
        }

    def _get_cursor_path(self) -> str:
        import os
        return os.path.join(os.path.dirname(os.path.dirname(__file__)), ".ekcd_cursor.json")

    def _read_cursor(self):
        import json, os
        p = self._get_cursor_path()
        with _CURSOR_LOCK:
            if os.path.exists(p):
                try:
                    with open(p, "r", encoding="utf-8") as f:
                        return json.load(f).get("last_record_id")
                except Exception:
                    return None
        return None

    def _write_cursor(self, last_record_id):
        import json, os
        p = self._get_cursor_path()
        with _CURSOR_LOCK:
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"last_record_id": last_record_id}, f)
            for attempt in range(5):
                try:
                    os.replace(tmp, p)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.01 * (attempt + 1))

    def generate_candidates(
        self,
        target_document_ids: list = None,
        after_record_id: int = None,
        reset_cursor: bool = False,
    ) -> dict:
        """
        Main execution workflow returning a CandidateGenerationReport.
        Uses cursor-based record continuation, bounded batch persistence (no silent candidate drop),
        and explicit strategy-level status tracking.
        """
        start_time = time.time()
        batch_id = f"{datetime.utcnow().strftime('%Y%m%d')}-{uuid.uuid4()}"
        
        # 1. Load and validate candidate rules configuration
        config = RulesLoader.load_rules()
        CandidateValidator.validate_rules_config(config)
        
        from django.db.models import Q
        from common.unified_file_extractor import UnifiedFileExtractor
        from ..models import KnowledgeConflict, KnowledgeCandidate
        
        # 2. Fetch registry documents and records (Strictly active Team Repository objects with existing physical files)
        raw_docs = list(self.doc_repo.list_active())
        docs = []
        for d in raw_docs:
            meta_repo = d.metadata.get('repository_type') if isinstance(d.metadata, dict) else None
            folder_repo = d.folder.repository_type if d.folder else None
            path_str = (d.logical_path or '').lower()
            
            is_personal = meta_repo == 'personal' or folder_repo == 'personal' or path_str.startswith('personal/')
            
            if d.repository_status == 'ACTIVE' and not is_personal and (not d.folder or not d.folder.is_deleted):
                resolved_p = UnifiedFileExtractor.resolve_physical_file_path(d)
                if resolved_p or (d.record_count and d.record_count > 0) or d.raw_content:
                    docs.append(d)
                    
        active_doc_ids = set(d.id for d in docs)
        target_id_set = {str(x) for x in target_document_ids} if target_document_ids else None
        cursor_id = None if (reset_cursor or target_id_set) else (
            after_record_id if after_record_id is not None else self._read_cursor()
        )
        records_qs = (
            KnowledgeRecord.objects.filter(knowledge_document_id__in=active_doc_ids)
            .only('id', 'knowledge_document_id', 'canonical_data', 'additional_fields', 'updated_at')
            .order_by('id')
        )
        if cursor_id is not None:
            records_qs = records_qs.filter(id__gt=cursor_id)

        max_records_per_run = int(config.get("max_records_per_run", 5000))
        records = []
        has_more_records = False
        for rec in records_qs.iterator(chunk_size=500):
            if len(records) >= max_records_per_run:
                has_more_records = True
                break
            records.append(rec)

        # If cursor reached past the end (e.g. records deleted or new test DB), wrap around to start
        if cursor_id is not None and not records:
            cursor_id = None
            base_qs = (
                KnowledgeRecord.objects.filter(knowledge_document_id__in=active_doc_ids)
                .only('id', 'knowledge_document_id', 'canonical_data', 'additional_fields', 'updated_at')
                .order_by('id')
            )
            for rec in base_qs.iterator(chunk_size=500):
                if len(records) >= max_records_per_run:
                    has_more_records = True
                    break
                records.append(rec)

        next_cursor_id = records[-1].id if (has_more_records and records) else None
        CandidateValidator.validate_generation_inputs(docs, records)

        logger.info(
            f"[Batch: {batch_id}] Beginning candidate generation for {len(docs)} documents "
            f"and {len(records)} streamed records (cursor_after={cursor_id}, has_more={has_more_records})."
        )
        
        # 3. Extract and normalize segment components
        all_segments = []
        
        # Process document objects
        for doc in docs:
            raw_segments = self.doc_extractor.extract(doc)
            for raw_seg in raw_segments:
                norm_text = self.normalizer.normalize(raw_seg["text"])
                # Segment raw text semantically into sentences/paragraphs
                sub_segments = self.segmenter.segment(norm_text.original, source_id=str(doc.id))
                for sub in sub_segments:
                    norm_sub = self.normalizer.normalize(sub["text"])
                    all_segments.append({
                        "segment_id": sub["segment_id"],
                        "text": norm_sub.original,           # Preserved original text
                        "normalized": norm_sub.normalized,   # Lowercase copy for matching
                        "type": sub["type"],
                        "page": sub.get("page"),
                        "section": sub.get("section"),
                        "metadata": {
                            **raw_seg["metadata"],
                            "type": sub["type"]
                        }
                    })
                    
        # Process record objects
        for record in records:
            raw_segments = self.rec_extractor.extract(record)
            for raw_seg in raw_segments:
                norm_text = self.normalizer.normalize(raw_seg["text"])
                all_segments.append({
                    "segment_id": raw_seg["segment_id"],
                    "text": norm_text.original,
                    "normalized": norm_text.normalized,
                    "type": "record",
                    "page": None,
                    "section": raw_seg.get("section"),
                    "metadata": raw_seg["metadata"]
                })
                
        # 4. Resolve active strategies from registry and stream-persist per batch (no unbounded raw_candidates list)
        active_strategies = StrategyRegistry.get_active_strategies(config)
        strategy_statuses = []
        failed_strategies = 0
        persist_chunk_size = int(config.get("persist_batch_size", 500))
        seen_hashes = set()
        raw_pairs_total = 0
        dedup_total = 0
        duplicates_removed_total = 0
        created_total = 0
        reused_total = 0
        updated_total = 0

        def _flush_pairs(pairs_batch):
            nonlocal raw_pairs_total, dedup_total, duplicates_removed_total
            nonlocal created_total, reused_total, updated_total
            if not pairs_batch:
                return
            if target_id_set:
                pairs_batch = [
                    c for c in pairs_batch
                    if str(c.get("source_document_id")) in target_id_set
                    or str(c.get("target_document_id")) in target_id_set
                ]
            if not pairs_batch:
                return
            raw_pairs_total += len(pairs_batch)
            dedup_batch, dups = CandidateDeduplicator.deduplicate(pairs_batch)
            duplicates_removed_total += dups
            # Cross-batch hash deduplication
            fresh_batch = []
            for cand_data in dedup_batch:
                CandidateValidator.validate_candidate_fields(cand_data)
                built = CandidateBuilder.build(cand_data, batch_id)
                if built.candidate_hash in seen_hashes:
                    duplicates_removed_total += 1
                    continue
                seen_hashes.add(built.candidate_hash)
                fresh_batch.append(built)
            dedup_total += len(fresh_batch)
            for i in range(0, len(fresh_batch), persist_chunk_size):
                chunk = fresh_batch[i:i + persist_chunk_size]
                res_stats = self.candidate_repo.bulk_create_with_stats(chunk, batch_size=persist_chunk_size)
                created_total += res_stats["created_count"]
                reused_total += res_stats["reused_count"]
                updated_total += res_stats["updated_count"]

        for strategy in active_strategies:
            strat_name = strategy.__class__.__name__
            logger.debug(f"Executing pairing strategy: {strat_name}")
            try:
                if strat_name == "UniversalCrossCheckStrategy":
                    # 1) Document-level matching runs ONCE per generation
                    doc_pairs = strategy.generate_pairs(
                        docs, records, all_segments,
                        include_documents=True, include_records=False,
                    )
                    _flush_pairs(doc_pairs)
                    del doc_pairs

                    # 2) Record-level cross-batch matching paginates & flushes per 300-record slice
                    rec_seg_total = sum(1 for s in all_segments if s["segment_id"].startswith("rec-") and s["segment_id"].endswith("-full"))
                    offset = 0
                    page_sz = 300
                    while offset < rec_seg_total:
                        rec_pairs = strategy.generate_pairs(
                            docs, records, all_segments,
                            record_offset=offset, record_batch_size=page_sz,
                            max_pairs_per_doc_pair=config.get("max_pairs_per_doc_pair"),
                            include_documents=False, include_records=True,
                        )
                        _flush_pairs(rec_pairs)
                        del rec_pairs
                        offset += page_sz
                else:
                    strategy_pairs = strategy.generate_pairs(docs, records, all_segments)
                    _flush_pairs(strategy_pairs)
                    del strategy_pairs
                strategy_statuses.append({"strategy": strat_name, "status": "SUCCESS", "error": None})
            except Exception as e:
                failed_strategies += 1
                logger.error(f"Strategy {strat_name} failed during execution: {str(e)}", exc_info=True)
                strategy_statuses.append({"strategy": strat_name, "status": "FAILED", "error": str(e)})

        if failed_strategies == 0:
            generation_status = "COMPLETE"
        elif failed_strategies < len(active_strategies):
            generation_status = "PARTIAL"
        else:
            generation_status = "FAILED"

        # Advance cursor ONLY when all enabled strategies succeeded (never skip unprocessed work after failure)
        if not target_id_set and generation_status == "COMPLETE":
            self._write_cursor(next_cursor_id)

        num_docs = len(docs)
        num_records = len(records)
        num_segments = len(all_segments)

        all_segments.clear()
        seen_hashes.clear()
        records.clear()

        elapsed_duration = time.time() - start_time
        logger.info(
            f"[Batch: {batch_id}] Generation {generation_status}: created={created_total}, "
            f"reused={reused_total}, updated={updated_total} in {elapsed_duration:.3f}s."
        )

        return {
            "batch_id": batch_id,
            "generation_status": generation_status,
            "strategy_statuses": strategy_statuses,
            "documents_processed": num_docs,
            "records_processed": num_records,
            "segments_generated": num_segments,
            "raw_pairs_generated": raw_pairs_total,
            "deduplicated_candidates": dedup_total,
            "candidates_persisted": created_total,
            "candidates_reused": reused_total,
            "candidates_updated": updated_total,
            "duplicates_removed": duplicates_removed_total,
            "has_more_records": has_more_records,
            "next_cursor_id": next_cursor_id,
            "execution_time": round(elapsed_duration, 4)
        }

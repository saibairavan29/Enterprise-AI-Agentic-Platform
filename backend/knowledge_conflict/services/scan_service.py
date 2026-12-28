import hashlib
import json
import logging
import threading
from datetime import timedelta
from typing import Dict, Any, Tuple, List

from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from repository.models import KnowledgeDocument, KnowledgeRecord
from ..models import KnowledgeCandidate, KnowledgeConflict, ConflictScanRun
from ..rules.rules_loader import RulesLoader
from .orchestration import CandidateOrchestrationService
from ..detection.services.orchestration import ConflictDetectionOrchestrator

logger = logging.getLogger('enterprise')

_SCAN_LOCK = threading.Lock()


class IncrementalConflictScanService:
    """
    Coordinates database-backed incremental conflict scanning, repository/config
    fingerprinting, stale-result invalidation, and resumable bounded batch detection.
    """

    def compute_repository_fingerprint(self) -> Tuple[str, Dict[str, str]]:
        """
        Compute a deterministic SHA-256 fingerprint across all ACTIVE KnowledgeDocuments
        (identity, title, version, file hash, raw content) and their KnowledgeRecords.
        Returns (repository_fingerprint_hex, per_document_fingerprint_map).
        """
        doc_hashes: Dict[str, hashlib._Hash] = {}
        doc_meta_order: List[str] = []

        docs_qs = (
            KnowledgeDocument.objects.filter(repository_status='ACTIVE')
            .select_related('source_document')
            .only(
                'id', 'title', 'current_version', 'updated_at',
                'raw_content', 'source_document__file_hash',
            )
            .order_by('id')
        )
        for doc in docs_qs.iterator(chunk_size=200):
            d_id = str(doc.id)
            doc_meta_order.append(d_id)
            h = hashlib.sha256()
            src_hash = ''
            if getattr(doc, 'source_document', None) is not None:
                src_hash = doc.source_document.file_hash or ''
            content_digest = hashlib.sha256(
                (doc.raw_content or '').encode('utf-8', errors='ignore')
            ).hexdigest()
            h.update(
                f"{d_id}|{doc.title}|{doc.current_version}|{src_hash}|{content_digest}".encode('utf-8')
            )
            doc_hashes[d_id] = h

        recs_qs = (
            KnowledgeRecord.objects.filter(knowledge_document__repository_status='ACTIVE')
            .order_by('knowledge_document_id', 'id')
            .values_list('id', 'knowledge_document_id', 'canonical_data', 'additional_fields')
        )
        rec_count = 0
        for rec_id, doc_uuid, can_data, add_fields in recs_qs.iterator(chunk_size=1000):
            rec_count += 1
            d_id = str(doc_uuid)
            if d_id in doc_hashes:
                doc_hashes[d_id].update(
                    f"|R:{rec_id}:{json.dumps(can_data or {}, sort_keys=True, default=str)}:"
                    f"{json.dumps(add_fields or {}, sort_keys=True, default=str)}".encode('utf-8')
                )

        doc_fp_map = {d_id: doc_hashes[d_id].hexdigest() for d_id in doc_meta_order}
        master = hashlib.sha256()
        master.update(f"docs={len(doc_meta_order)}|recs={rec_count}".encode('utf-8'))
        for d_id in doc_meta_order:
            master.update(f"|{d_id}:{doc_fp_map[d_id]}".encode('utf-8'))
        return master.hexdigest(), doc_fp_map

    def compute_config_fingerprint(self) -> Tuple[str, str]:
        """
        Compute a deterministic SHA-256 fingerprint of rules, thresholds,
        active pairing strategies, and embedding/classifier configuration.
        """
        config = RulesLoader.load_rules()
        model_version = str(config.get('embedding_model', 'MiniLMEmbedding'))
        payload = {
            'config': config,
            'model_version': model_version,
            'rules_version': '1.0',
            'pipeline_version': '3.0',
        }
        digest = hashlib.sha256(
            json.dumps(payload, sort_keys=True, default=str).encode('utf-8')
        ).hexdigest()
        return digest, model_version

    def _persisted_conflict_summary(self) -> Dict[str, Any]:
        qs = KnowledgeConflict.objects.exclude(status='ARCHIVED')
        counts = dict(qs.values_list('conflict_type').annotate(n=Count('id')))
        total = sum(counts.values())
        return {
            'conflicts': counts.get('CONFLICTING', 0),
            'duplicates': counts.get('DUPLICATE', 0),
            'outdated': counts.get('OUTDATED', 0),
            'consistent': counts.get('CONSISTENT', 0),
            'total_detected': total,
        }

    def execute_incremental_scan(
        self,
        batch_size: int = 500,
        force_rescan: bool = False,
        max_batches: int = None,
    ) -> Dict[str, Any]:
        """
        Execute an incremental, resumable, bounded-batch conflict scan.
        Reuses persisted results when repository + configuration fingerprints match.
        """
        if not _SCAN_LOCK.acquire(blocking=False):
            running = ConflictScanRun.objects.filter(status='RUNNING').order_by('-started_at').first()
            return {
                'scan_id': str(running.scan_id) if running else None,
                'scan_status': 'ALREADY_RUNNING',
                'reused_previous_scan': False,
                'candidates_generated': 0,
                'processed_candidates': 0,
                'total_processed': 0,
                'generated_conflicts': 0,
                **self._persisted_conflict_summary(),
            }

        try:
            repo_fp, doc_fp_map = self.compute_repository_fingerprint()
            cfg_fp, model_version = self.compute_config_fingerprint()

            # Check DB-level active RUNNING scan (guard against stale >30min crashed runs)
            stale_cutoff = timezone.now() - timedelta(minutes=30)
            active_run = ConflictScanRun.objects.filter(
                status='RUNNING', started_at__gte=stale_cutoff
            ).order_by('-started_at').first()
            if active_run is not None:
                return {
                    'scan_id': str(active_run.scan_id),
                    'scan_status': 'ALREADY_RUNNING',
                    'reused_previous_scan': False,
                    'candidates_generated': 0,
                    'total_processed': 0,
                    **self._persisted_conflict_summary(),
                }

            latest_completed = (
                ConflictScanRun.objects.filter(status='COMPLETED')
                .order_by('-completed_at', '-id')
                .first()
            )
            has_pending = KnowledgeCandidate.objects.filter(
                status__in=['GENERATED', 'QUEUED']
            ).exists()

            # 1. No-change path: genuine DB-backed reuse
            if (
                not force_rescan
                and latest_completed is not None
                and latest_completed.repository_fingerprint == repo_fp
                and latest_completed.config_fingerprint == cfg_fp
                and not has_pending
            ):
                summary = self._persisted_conflict_summary()
                return {
                    'scan_id': str(latest_completed.scan_id),
                    'scan_status': 'REUSED',
                    'reused_previous_scan': True,
                    'candidates_generated': 0,
                    'processed_candidates': 0,
                    'total_processed': 0,
                    'generated_conflicts': summary['total_detected'],
                    'conflicts_reused': summary['total_detected'],
                    'stale_invalidated': 0,
                    'elapsed_time': 0.0,
                    **summary,
                }

            # 2. Check for resumable PARTIAL scan with matching fingerprints
            partial_run = None
            if not force_rescan:
                partial_run = (
                    ConflictScanRun.objects.filter(
                        status='PARTIAL',
                        repository_fingerprint=repo_fp,
                        config_fingerprint=cfg_fp,
                    )
                    .order_by('-started_at', '-id')
                    .first()
                )

            cand_service = CandidateOrchestrationService()
            det_orchestrator = ConflictDetectionOrchestrator()
            stale_invalidated = 0
            candidates_generated = 0
            gen_status = 'COMPLETE'

            if partial_run is not None and has_pending:
                scan_run = partial_run
                scan_run.status = 'RUNNING'
                scan_run.save(update_fields=['status'])
                resume_after = scan_run.last_processed_candidate_id or 0
            else:
                # 3. Change-detected path: determine affected documents & invalidate stale evidence
                config_changed = (
                    force_rescan
                    or latest_completed is None
                    or latest_completed.config_fingerprint != cfg_fp
                )
                prev_doc_map = (latest_completed.metadata or {}).get('doc_fingerprints', {}) if latest_completed else {}

                if config_changed:
                    # Full bounded rescan required when config/model changes or no baseline scan exists
                    target_doc_ids = None
                    if force_rescan or (latest_completed is not None and latest_completed.config_fingerprint != cfg_fp):
                        for d_id in set(prev_doc_map.keys()) | set(doc_fp_map.keys()):
                            inv = cand_service.invalidate_document_conflicts(d_id)
                            stale_invalidated += inv['conflicts_invalidated']
                else:
                    deleted_docs = set(prev_doc_map.keys()) - set(doc_fp_map.keys())
                    modified_docs = {
                        d_id for d_id, fp in doc_fp_map.items()
                        if d_id in prev_doc_map and prev_doc_map[d_id] != fp
                    }
                    new_docs = set(doc_fp_map.keys()) - set(prev_doc_map.keys())

                    for d_id in deleted_docs | modified_docs:
                        inv = cand_service.invalidate_document_conflicts(d_id)
                        stale_invalidated += inv['conflicts_invalidated']

                    affected = list(modified_docs | new_docs)
                    target_doc_ids = affected if affected else []

                if target_doc_ids is None or len(target_doc_ids) > 0:
                    cand_report = cand_service.generate_candidates(
                        target_document_ids=target_doc_ids,
                        reset_cursor=(target_doc_ids is None),
                    )
                    candidates_generated = cand_report.get('candidates_persisted', 0)
                    gen_status = cand_report.get('generation_status', 'COMPLETE')

                pending_total = KnowledgeCandidate.objects.filter(
                    status__in=['GENERATED', 'QUEUED']
                ).count()

                scan_run = ConflictScanRun.objects.create(
                    repository_fingerprint=repo_fp,
                    config_fingerprint=cfg_fp,
                    model_version=model_version,
                    status='RUNNING',
                    total_candidates=pending_total,
                    stale_invalidated=stale_invalidated,
                    metadata={'doc_fingerprints': doc_fp_map},
                )
                resume_after = 0

            # 4. Run bounded batch conflict detection
            det_report = det_orchestrator.run_detection(
                batch_size=batch_size,
                after_candidate_id=resume_after,
                max_batches=max_batches,
                scan_run=scan_run,
            )

            still_pending = KnowledgeCandidate.objects.filter(
                status__in=['GENERATED', 'QUEUED']
            ).exists()
            if gen_status == 'COMPLETE' and det_report.get('failed_candidates', 0) == 0 and not still_pending:
                scan_run.status = 'COMPLETED'
                scan_run.completed_at = timezone.now()
            else:
                scan_run.status = 'PARTIAL'
            scan_run.save(update_fields=['status', 'completed_at'])

            summary = self._persisted_conflict_summary()
            det_report['scan_id'] = str(scan_run.scan_id)
            det_report['scan_status'] = scan_run.status
            det_report['reused_previous_scan'] = False
            det_report['candidates_generated'] = candidates_generated
            det_report['stale_invalidated'] = stale_invalidated
            det_report['persisted_summary'] = summary
            return det_report
        finally:
            _SCAN_LOCK.release()

import time
import logging
from datetime import datetime
from django.db import transaction

from ..rules.rules_loader import RulesLoader
from ..validators.conflict_validator import ConflictValidator
from ..embeddings.embedding_registry import EmbeddingModelRegistry
from ..similarity.similarity_engine import SimilarityEngine
from ..evidence.evidence_extractor import EvidenceExtractor
from ..classifiers.classifiers import ClassifierRegistry
from ..repositories.conflict_repository import ConflictRepository
from ..builders.builders import ConflictBuilder, StatisticsBuilder
from ...repositories.candidate_repository import CandidateRepository
from ..cache.embedding_cache import EmbeddingCache

logger = logging.getLogger('enterprise')

class DetectionService:
    """
    Core service coordinating embedding resolution, similarity engine matching,
    evidence extraction, and classifier registry decisions for a single candidate.
    """
    def __init__(self, config: dict, similarity_engine: SimilarityEngine):
        self.config = config
        self.similarity_engine = similarity_engine
        self.evidence_extractor = EvidenceExtractor(config)
        self.classifiers = ClassifierRegistry.get_active_classifiers(config)

    def process_candidate(self, candidate) -> tuple:
        """
        Executes comparison stages on a candidate pair.
        Returns a tuple: (classification_result_dict, similarity_report_dict)
        """
        # 1. Compute multi-metric similarities
        sim_report = self.similarity_engine.compare_texts(candidate.source_text, candidate.target_text)
        
        # 2. Extract structural and semantic evidence
        evidence = self.evidence_extractor.extract_evidence(candidate, sim_report)
        
        # 3. Classify pair through priority classifiers
        match = None
        for classifier in self.classifiers:
            res = classifier.classify(candidate, sim_report, evidence)
            if res is not None:
                # Add metadata parameters
                res["classifier_used"] = classifier.__class__.__name__
                match = res
                break
                
        # Fallback to UNKNOWN if no classifier registered a match
        if match is None:
            match = {
                "conflict_type": "UNKNOWN",
                "severity": "LOW",
                "confidence": 0.5,
                "explanation": "No matching classification rules met.",
                "evidence": evidence,
                "classifier_used": "None"
            }
            
        return match, sim_report


class ConflictDetectionOrchestrator:
    """
    Orchestrates the E2E conflict detection execution block over stored candidates list.
    """
    def __init__(self):
        self.candidate_repo = CandidateRepository()
        self.conflict_repo = ConflictRepository()
        self.cache = EmbeddingCache()

    def run_detection(
        self,
        batch_size: int = 500,
        after_candidate_id: int = 0,
        max_batches: int = None,
        scan_run=None,
    ) -> dict:
        """
        Streams pending KnowledgeCandidate records ('GENERATED', 'QUEUED') in bounded
        primary-key batches (default 500, max 1000), reuses MiniLM + EmbeddingCache,
        persists KnowledgeConflicts idempotently, and bulk-updates statuses.
        """
        from ...models import KnowledgeCandidate, KnowledgeConflict

        start_time = time.time()
        eff_batch_size = max(1, min(int(batch_size or 500), 1000))

        # 1. Load configuration rules
        config = RulesLoader.load_rules()
        ConflictValidator.validate_rules_config(config)

        base_qs = KnowledgeCandidate.objects.filter(
            status__in=['GENERATED', 'QUEUED'],
            id__gt=int(after_candidate_id or 0),
        )
        if not base_qs.exists():
            logger.info("No pending candidates found. Skipping conflict detection run.")
            report = StatisticsBuilder.build_report([], 0, self.cache.stats, 0.0)
            report["batches_processed"] = 0
            report["failed_candidates"] = 0
            report["last_processed_candidate_id"] = after_candidate_id
            return report

        # 2. Initialize embedding model and similarity engine ONCE across all batches
        model_name = config.get("embedding_model", "MiniLMEmbedding")
        emb_model = EmbeddingModelRegistry.get_model(model_name, config)
        sim_engine = SimilarityEngine(emb_model)
        detection_service = DetectionService(config, sim_engine)

        total_processed = 0
        total_failed = 0
        batches_processed = 0
        last_id = int(after_candidate_id or 0)
        first_batch_id = "N/A"
        agg_counts = {"conflicts": 0, "duplicates": 0, "outdated": 0, "consistent": 0}
        sample_conflicts = []

        while True:
            if max_batches is not None and batches_processed >= max_batches:
                break

            batch = list(
                KnowledgeCandidate.objects.filter(
                    status__in=['GENERATED', 'QUEUED'],
                    id__gt=last_id,
                )
                .order_by('id')[:eff_batch_size]
            )
            if not batch:
                break

            batches_processed += 1
            if first_batch_id == "N/A":
                first_batch_id = batch[0].batch_id

            batch_ids = [c.id for c in batch]
            KnowledgeCandidate.objects.filter(id__in=batch_ids).update(status='PROCESSING')

            # Idempotency: skip creating duplicate KnowledgeConflict for candidates already having one
            existing_cand_ids = set(
                KnowledgeConflict.objects.filter(knowledge_candidate_id__in=batch_ids)
                .values_list('knowledge_candidate_id', flat=True)
            )

            batch_conflicts = []
            processed_ids = []
            failed_ids = []

            for candidate in batch:
                total_processed += 1
                if candidate.id in existing_cand_ids:
                    processed_ids.append(candidate.id)
                    continue

                trace = {
                    "candidate_id": str(candidate.candidate_id),
                    "started_at": datetime.utcnow().isoformat() + "Z",
                }
                try:
                    classification, sim_report = detection_service.process_candidate(candidate)
                    overall_sim = sim_report.get("overall_similarity", 0.0)
                    c_type = classification.get("conflict_type", "UNKNOWN")

                    if overall_sim >= 0.25 or c_type in ['CONFLICTING', 'DUPLICATE', 'OUTDATED', 'CONSISTENT']:
                        conflict_obj = ConflictBuilder.build(candidate, classification, sim_report, trace)
                        ConflictValidator.validate_conflict_fields(conflict_obj.__dict__)
                        batch_conflicts.append(conflict_obj)
                        if c_type == 'CONFLICTING':
                            agg_counts["conflicts"] += 1
                        elif c_type == 'DUPLICATE':
                            agg_counts["duplicates"] += 1
                        elif c_type == 'OUTDATED':
                            agg_counts["outdated"] += 1
                        elif c_type == 'CONSISTENT':
                            agg_counts["consistent"] += 1
                    processed_ids.append(candidate.id)
                except Exception as e:
                    total_failed += 1
                    failed_ids.append(candidate.id)
                    logger.error(f"Failed to process candidate {candidate.candidate_id}: {str(e)}", exc_info=True)

            with transaction.atomic():
                if batch_conflicts:
                    self.conflict_repo.bulk_create(batch_conflicts, batch_size=eff_batch_size)
                if processed_ids:
                    KnowledgeCandidate.objects.filter(id__in=processed_ids).update(status='PROCESSED')
                if failed_ids:
                    KnowledgeCandidate.objects.filter(id__in=failed_ids).update(status='FAILED')
                last_id = batch[-1].id
                if scan_run is not None:
                    scan_run.last_processed_candidate_id = last_id
                    scan_run.processed_candidates += len(processed_ids)
                    scan_run.failed_candidates += len(failed_ids)
                    scan_run.conflicts_generated += len(batch_conflicts)
                    scan_run.save(update_fields=[
                        'last_processed_candidate_id',
                        'processed_candidates',
                        'failed_candidates',
                        'conflicts_generated',
                    ])

            if len(sample_conflicts) < 200 and batch_conflicts:
                sample_conflicts.extend(batch_conflicts[: 200 - len(sample_conflicts)])
            del batch, batch_ids, existing_cand_ids, batch_conflicts, processed_ids, failed_ids

        elapsed_time = time.time() - start_time
        report = StatisticsBuilder.build_report(
            conflicts_list=sample_conflicts,
            total_processed=total_processed,
            cache_stats=self.cache.stats,
            elapsed_time=elapsed_time,
            batch_id=first_batch_id,
            model_version=model_name,
            rules_version="1.0",
            pipeline_version="3.0",
        )
        # Override sample-based counts with exact full-run aggregates
        report["conflicts"] = agg_counts["conflicts"]
        report["duplicates"] = agg_counts["duplicates"]
        report["outdated"] = agg_counts["outdated"]
        report["consistent"] = agg_counts["consistent"]
        report["total_detected"] = sum(agg_counts.values())
        report["generated_conflicts"] = report["total_detected"]
        report["batches_processed"] = batches_processed
        report["failed_candidates"] = total_failed
        report["last_processed_candidate_id"] = last_id

        logger.info(
            f"Conflict detection completed across {batches_processed} batch(es). "
            f"Found {report['conflicts']} conflicts, {report['duplicates']} duplicates, "
            f"{report['outdated']} outdated records (failed={total_failed})."
        )
        return report


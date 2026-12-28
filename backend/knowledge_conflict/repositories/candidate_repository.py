from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Q
from ..models import KnowledgeCandidate

class CandidateRepository:
    """
    Data access layer for operations on KnowledgeCandidate database records,
    decoupling service actions from direct Django ORM calls.
    """
    def get_by_id(self, candidate_id) -> KnowledgeCandidate:
        try:
            return KnowledgeCandidate.objects.get(candidate_id=candidate_id)
        except ObjectDoesNotExist:
            return None

    def get_by_hash(self, candidate_hash) -> KnowledgeCandidate:
        try:
            return KnowledgeCandidate.objects.get(candidate_hash=candidate_hash)
        except ObjectDoesNotExist:
            return None

    def list_by_batch(self, batch_id) -> list:
        return list(KnowledgeCandidate.objects.filter(batch_id=batch_id))

    def list_by_document(self, document_id) -> list:
        return list(KnowledgeCandidate.objects.filter(
            Q(source_document_id=document_id) | Q(target_document_id=document_id)
        ))

    def create(self, **fields) -> KnowledgeCandidate:
        return KnowledgeCandidate.objects.create(**fields)

    def bulk_create_with_stats(self, candidates_list, batch_size=500) -> dict:
        """
        Transaction-safe bulk insert with duplicate-hash handling and accurate counts.
        Returns dict with created objects and created/reused/updated counts.
        """
        if not candidates_list:
            return {"created": [], "created_count": 0, "reused_count": 0, "updated_count": 0}

        all_hashes = [c.candidate_hash for c in candidates_list]
        existing_hashes = set()
        chunk_size = 500
        for i in range(0, len(all_hashes), chunk_size):
            chunk = all_hashes[i:i + chunk_size]
            existing_hashes.update(
                KnowledgeCandidate.objects.filter(candidate_hash__in=chunk).values_list('candidate_hash', flat=True)
            )

        updated_count = 0
        reused_count = len(existing_hashes)
        filtered_list = [c for c in candidates_list if c.candidate_hash not in existing_hashes]

        with transaction.atomic():
            if existing_hashes:
                # Preserve PROCESSED candidates; only re-queue FAILED/QUEUED rows
                updated_count = KnowledgeCandidate.objects.filter(
                    candidate_hash__in=existing_hashes,
                    status__in=['QUEUED', 'FAILED'],
                ).update(status='GENERATED')

            created = []
            if filtered_list:
                created = KnowledgeCandidate.objects.bulk_create(
                    filtered_list, batch_size=batch_size, ignore_conflicts=True
                )

        return {
            "created": created,
            "created_count": len(created),
            "reused_count": reused_count,
            "updated_count": updated_count,
        }

    def bulk_create(self, candidates_list, batch_size=500) -> list:
        """
        Bulk inserts KnowledgeCandidate objects, filtering out duplicates by hash.
        Returns the list of created records.
        """
        return self.bulk_create_with_stats(candidates_list, batch_size=batch_size)["created"]

    def delete_by_batch(self, batch_id):
        return KnowledgeCandidate.objects.filter(batch_id=batch_id).delete()

    def archive_by_batch(self, batch_id):
        """
        Updates the status of all candidates in a batch to ARCHIVED.
        """
        return KnowledgeCandidate.objects.filter(batch_id=batch_id).update(status='ARCHIVED')

    def get_all(self, limit: int = 5000) -> list:
        qs = KnowledgeCandidate.objects.order_by('-created_at')
        if limit is not None and limit > 0:
            qs = qs[:limit]
        return list(qs.iterator(chunk_size=1000))

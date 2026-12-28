from django.db import models
from repository.models import KnowledgeRelationship

class RelationshipRepository:
    """
    Data access layer for operations on KnowledgeRelationship.
    """
    def list_by_document(self, knowledge_document_id):
        return KnowledgeRelationship.objects.filter(
            models.Q(source_document_id=knowledge_document_id) | 
            models.Q(target_document_id=knowledge_document_id)
        )

    def create(self, **fields):
        rel = KnowledgeRelationship.objects.create(**fields)
        try:
            from ekcd.graph_service import UniversalKnowledgeGraphService
            from knowledge_assistant.orchestrator import DynamicKnowledgeOrchestrator

            kg = UniversalKnowledgeGraphService()
            for doc in (getattr(rel, "source_document", None), getattr(rel, "target_document", None)):
                if doc is not None:
                    meta = doc.metadata or {}
                    rtype = meta.get("repository_type") or (doc.folder.repository_type if doc.folder else "team")
                    uid = doc.owner_id or meta.get("owner_id")
                    kg.invalidate_scope(repository_type=rtype, user_id=uid)
            DynamicKnowledgeOrchestrator.invalidate_response_cache()
        except Exception:
            pass
        return rel

import re
import logging
import json
from rest_framework import status, permissions
from rest_framework.views import APIView
from rest_framework.response import Response
from .models import AssistantSession, AssistantMessage
from .serializers import (
    AssistantSessionSerializer,
    AssistantSessionListSerializer,
    AssistantMessageSerializer
)
from .orchestrator import DynamicKnowledgeOrchestrator
from .rag_service import SemanticRAGService
from ekcd.graph_service import UniversalKnowledgeGraphService

logger = logging.getLogger('enterprise')

def make_json_serializable(obj):
    """
    Recursively converts sets, tuples, UUIDs, and custom objects into JSON-serializable primitives.
    """
    if isinstance(obj, dict):
        return {str(k): make_json_serializable(v) for k, v in obj.items()}
    elif isinstance(obj, (list, set, tuple)):
        return [make_json_serializable(item) for item in obj]
    elif hasattr(obj, '__dict__'):
        return str(obj)
    elif hasattr(obj, 'isoformat'):
        return obj.isoformat()
    return obj


def _format_display_path(doc) -> str:
    """Formats a user-friendly repository display path without exposing server filesystem paths."""
    meta = getattr(doc, 'metadata', None) or {}
    folder = getattr(doc, 'folder', None)
    repo_type = meta.get('repository_type') or (folder.repository_type if folder else 'team')
    repo_label = 'Personal Repository' if str(repo_type).lower() == 'personal' else 'Team Repository'
    lpath = (getattr(doc, 'logical_path', '') or '').strip('/')
    parts = [p for p in lpath.split('/') if p]
    while parts and parts[0].lower() in ('team', 'personal'):
        parts.pop(0)
    if not parts and getattr(doc, 'title', None):
        parts = [doc.title]
    return f"{repo_label} / " + " / ".join(parts)


def get_session_active_file_context(session, user) -> dict:
    """
    Returns the validated active file context for an AssistantSession, or None if cleared/inaccessible.
    Revalidates authorization and ACTIVE status on every read.
    """
    if session is None or user is None or not getattr(user, 'is_authenticated', False):
        return None
    marker = (
        session.messages.filter(role='system', intent_category__in=['FILE_CONTEXT_UPDATED', 'FILE_CONTEXT_CLEARED'])
        .order_by('-created_at', '-id')
        .first()
    )
    if not marker or marker.intent_category == 'FILE_CONTEXT_CLEARED':
        return None
    chunks = marker.evidence_chunks or []
    doc_id = chunks[0].get('document_id') if chunks and isinstance(chunks[0], dict) else None
    if not doc_id:
        return None
    orch = DynamicKnowledgeOrchestrator()
    auth_qs = orch._get_authorized_docs_queryset(user=user)
    doc = auth_qs.filter(id=doc_id, repository_status='ACTIVE').first()
    if not doc:
        return None
    meta = doc.metadata or {}
    repo_type = meta.get('repository_type') or (doc.folder.repository_type if doc.folder else 'team')
    return {
        "document_id": str(doc.id),
        "title": doc.title,
        "logical_path": doc.logical_path,
        "display_path": _format_display_path(doc),
        "repository_type": repo_type,
    }


def set_session_file_context(session, doc=None):
    """Persists a FILE_CONTEXT_UPDATED or FILE_CONTEXT_CLEARED marker on the session."""
    if session is None:
        return None
    if doc is None:
        AssistantMessage.objects.create(
            session=session,
            role='system',
            content="File context cleared.",
            intent_category='FILE_CONTEXT_CLEARED',
            retrieval_method='FILE_CONTEXT',
            evidence_chunks=[],
        )
        return None
    meta = getattr(doc, 'metadata', None) or {}
    repo_type = meta.get('repository_type') or (doc.folder.repository_type if doc.folder else 'team')
    ctx = {
        "document_id": str(doc.id),
        "title": doc.title,
        "logical_path": doc.logical_path,
        "display_path": _format_display_path(doc),
        "repository_type": repo_type,
    }
    AssistantMessage.objects.create(
        session=session,
        role='system',
        content=f"File context set to {doc.title}",
        intent_category='FILE_CONTEXT_UPDATED',
        retrieval_method='FILE_CONTEXT',
        evidence_chunks=[ctx],
    )
    return ctx


def _is_file_selection_only_query(query: str) -> bool:
    """Detects when the user submits just a repository path or explicit 'select/use <file>' command."""
    q = (query or "").strip()
    if not q:
        return False
    if re.fullmatch(r'(?:Team|Personal)/[^\s\n]+?\.(?:csv|xlsx|xls|pdf|docx|txt|json|png|jpg|jpeg)', q, re.IGNORECASE):
        return True
    if re.fullmatch(r'(?:use|select|open|switch\s+to|load)\s+(?:file\s+)?(?:(?:Team|Personal)/)?[^\s\n]+?\.(?:csv|xlsx|xls|pdf|docx|txt|json|png|jpg|jpeg)', q, re.IGNORECASE):
        return True
    return False


def generate_conversation_title(query: str) -> str:
    """
    Generates a clean, human-readable ChatGPT-style title from the initial meaningful query.
    Works generically across documents, receipts, sales datasets, and enterprise questions.
    """
    q_clean = query.strip()
    if not q_clean:
        return "New Conversation"

    # Specific topic detection heuristics (Generic)
    q_lower = q_clean.lower()
    if "internship" in q_lower:
        return "Internship Report Analysis"
    elif any(k in q_lower for k in ["sales", "dirty_100_rows", "revenue", "highest sold"]):
        return "Enterprise Sales Analysis"
    elif any(k in q_lower for k in ["receipt", "invoice", "x5100576", "x5100536", "tax invoice", "pharmacy"]):
        return "Receipt Analysis"
    elif "employee" in q_lower or "salary" in q_lower:
        return "Employee & Compensation Directory"
    elif "superstore" in q_lower:
        return "Superstore Profitability Analysis"
    elif "procurement" in q_lower:
        return "Procurement & Spend Analysis"
    elif "fraud" in q_lower or "attrition" in q_lower:
        return "HR Attrition & Fraud Analysis"

    # Generic file name cleaner
    match = re.search(r'([A-Za-z0-9_\-\s]+)\.(pdf|csv|xlsx|docx|jpg|png)', q_clean, re.IGNORECASE)
    if match:
        doc_name = match.group(1).replace('_', ' ').strip()
        doc_name = re.sub(r'\s+', ' ', doc_name)
        if len(doc_name) > 30:
            doc_name = doc_name[:27] + "..."
        return f"{doc_name.title()} Analysis"

    # Fallback to concise capitalized query snippet
    clean_snippet = re.sub(r'[\r\n\t]+', ' ', q_clean)
    clean_snippet = re.sub(r'\s+', ' ', clean_snippet).strip()
    if len(clean_snippet) > 35:
        clean_snippet = clean_snippet[:32] + "..."
    return clean_snippet[0].upper() + clean_snippet[1:]


class ChatQueryEndpoint(APIView):
    """
    POST /api/v1/knowledge-assistant/chat/
    Primary endpoint for Phase 6 Enterprise Knowledge Assistant.
    Executes hybrid RAG + KG query routing, calls local Phi-3.5 Mini LLM, and returns 4-level explanations.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        query = request.data.get('query', '').strip()
        session_id = request.data.get('session_id')

        if not query:
            return Response(
                {"error": "Query string cannot be empty.", "message": "Query string cannot be empty."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            # Retrieve or create session
            session = None
            if session_id:
                session = AssistantSession.objects.filter(id=session_id, user=request.user).first()
            
            if not session:
                title = generate_conversation_title(query)
                session = AssistantSession.objects.create(user=request.user, title=title)
            elif session.title in ["New Conversation", "Untitled Conversation"] or session.messages.exclude(role='system').count() <= 1:
                session.title = generate_conversation_title(query)
                session.save()

            orchestrator = DynamicKnowledgeOrchestrator()
            document_id = request.data.get('document_id')
            file_path_param = (request.data.get('file_path') or '').strip()
            clear_ctx = bool(request.data.get('clear_file_context'))

            if clear_ctx:
                set_session_file_context(session, None)

            if file_path_param and not document_id:
                matched_docs, _ = orchestrator._resolve_target_documents(file_path_param, user=request.user, session=session)
                if not matched_docs:
                    return Response({
                        "error": "File not found or unauthorized",
                        "message": f"I couldn't find an accessible file matching '{file_path_param}'. Please verify the repository path and your permissions.",
                    }, status=status.HTTP_404_NOT_FOUND)
                set_session_file_context(session, matched_docs[0])
                document_id = str(matched_docs[0].id)

            # Record User Query Message
            user_msg = AssistantMessage.objects.create(
                session=session,
                role='user',
                content=query
            )

            # Fast path: user submitted only a repository path or "use <file>" to set conversation file context
            if _is_file_selection_only_query(query):
                matched_docs, is_ambig = orchestrator._resolve_target_documents(query, user=request.user, session=session, document_id=document_id)
                if not matched_docs:
                    msg_txt = (
                        f"I couldn't find an accessible file matching `{query}` in your authorized repositories. "
                        f"Please verify the path (e.g., `Team/Team/...`) or check your access permissions."
                    )
                    assistant_msg = AssistantMessage.objects.create(
                        session=session,
                        role='assistant',
                        content=msg_txt,
                        intent_category='FILE_CONTEXT_ERROR',
                        retrieval_method='FILE_CONTEXT',
                        response_levels={"level_1": msg_txt, "level_2": msg_txt, "level_3": msg_txt, "level_4": msg_txt},
                        sources=[],
                        evidence_chunks=[],
                        knowledge_paths=[],
                        kg_path=[],
                        latency_seconds=0.02,
                    )
                else:
                    sel_doc = matched_docs[0]
                    ctx = set_session_file_context(session, sel_doc)
                    repo_label = "Personal Repository" if ctx["repository_type"] == "personal" else "Team Repository"
                    msg_txt = f"I've selected **{sel_doc.title}** from the {repo_label}. You can now ask questions about this file."
                    src_item = {
                        "dataset": repo_label,
                        "file_name": sel_doc.title,
                        "confidence": "100.0%",
                        "snippet": f"Active file context: {ctx['display_path']}",
                    }
                    assistant_msg = AssistantMessage.objects.create(
                        session=session,
                        role='assistant',
                        content=msg_txt,
                        intent_category='FILE_CONTEXT_SELECTED',
                        retrieval_method='FILE_CONTEXT',
                        response_levels={"level_1": msg_txt, "level_2": msg_txt, "level_3": msg_txt, "level_4": msg_txt},
                        sources=[src_item],
                        evidence_chunks=[{
                            "evidence_id": "ev_1",
                            "title": f"Selected File Context ({sel_doc.title})",
                            "text": f"Active file context set to {ctx['display_path']}.",
                            "source": sel_doc.title,
                            "document_id": str(sel_doc.id),
                            "source_type": sel_doc.title.rsplit('.', 1)[-1].upper() if '.' in sel_doc.title else "DOCUMENT",
                            "confidence": "100.0%",
                        }],
                        knowledge_paths=[],
                        kg_path=[],
                        latency_seconds=0.02,
                    )
                active_ctx = get_session_active_file_context(session, request.user)
                return Response({
                    "session_id": str(session.id),
                    "session_title": session.title,
                    "message_id": assistant_msg.id,
                    "active_file_context": active_ctx,
                    "query": query,
                    "answer": assistant_msg.content,
                    "response_levels": assistant_msg.response_levels,
                    "evidence_and_sources": {"supporting_evidence": assistant_msg.evidence_chunks, "sources": assistant_msg.sources},
                    "kg_path": [],
                    "claims_mapping": [],
                    "intent_category": assistant_msg.intent_category,
                    "retrieval_method": assistant_msg.retrieval_method,
                    "evidence_chunks": assistant_msg.evidence_chunks,
                    "knowledge_paths": [],
                    "sources": assistant_msg.sources,
                    "model_used": assistant_msg.model_used,
                    "latency_seconds": assistant_msg.latency_seconds,
                    "created_at": assistant_msg.created_at,
                }, status=status.HTTP_200_OK)

            # Inherit session's validated active file context unless query explicitly names another file/path or multiple files
            active_ctx = get_session_active_file_context(session, request.user)
            explicit_file_mentions = re.findall(r'(?:Team|Personal)/[^\s\n,;]+|[A-Za-z0-9_\-]+\.(?:csv|xlsx|xls|pdf|docx|txt|json|png|jpg|jpeg)\b', query, re.IGNORECASE)
            is_multi_file_q = len({m.lower() for m in explicit_file_mentions}) >= 2
            is_cross_file_q = is_multi_file_q or bool(re.search(r'\b(cross[\-\s]?file|across\s+files|both\s+files|compare\s+files|all\s+documents)\b', query.lower()))
            has_explicit_file_ref = len(explicit_file_mentions) >= 1
            explicit_docs_in_q = []
            if has_explicit_file_ref or not active_ctx:
                explicit_docs_in_q, _ = orchestrator._resolve_target_documents(query, user=request.user, session=None, document_id=None)
            effective_doc_id = document_id
            if is_multi_file_q:
                effective_doc_id = None
            elif not effective_doc_id and explicit_docs_in_q and has_explicit_file_ref:
                effective_doc_id = str(explicit_docs_in_q[0].id)
                set_session_file_context(session, explicit_docs_in_q[0])
            elif not effective_doc_id and active_ctx and not is_cross_file_q:
                effective_doc_id = active_ctx["document_id"]
            elif not effective_doc_id and explicit_docs_in_q:
                effective_doc_id = str(explicit_docs_in_q[0].id)

            # Execute Orchestrator Query Pipeline
            result = orchestrator.execute_query(query, user=request.user, session=session, document_id=effective_doc_id)

            # Persist newly resolved document as session's active file context if applicable
            resolved_doc_id = (result.get("execution_audit_trace") or {}).get("document_id")
            if resolved_doc_id and (not active_ctx or active_ctx["document_id"] != resolved_doc_id) and not is_cross_file_q:
                resolved_doc = orchestrator._get_authorized_docs_queryset(user=request.user).filter(id=resolved_doc_id).first()
                if resolved_doc:
                    set_session_file_context(session, resolved_doc)

            # Sanitize JSON payloads
            response_levels = make_json_serializable(result.get("response_levels", {}))
            kg_path = make_json_serializable(result.get("kg_path", []))
            evidence_chunks = make_json_serializable(result.get("evidence_chunks", []))
            knowledge_paths = make_json_serializable(result.get("knowledge_paths", []))
            sources = make_json_serializable(result.get("sources", []))
            claims_mapping = make_json_serializable(result.get("grounded_reasoning_state", {}).get("claims_mapping", []))
            evidence_and_sources = make_json_serializable(result.get("evidence_and_sources", {}))

            # Record Assistant Response Message with 4-Level Explanation
            assistant_msg = AssistantMessage.objects.create(
                session=session,
                role='assistant',
                content=result.get("answer", ""),
                intent_category=result.get("intent_category", "SEMANTIC_UNSTRUCTURED"),
                retrieval_method=result.get("retrieval_method", "HYBRID"),
                response_levels=response_levels,
                kg_path=kg_path,
                evidence_chunks=evidence_chunks,
                knowledge_paths=knowledge_paths,
                sources=sources,
                model_used=result.get("model_used", "Phi-3.5-Mini-3.8B-Q4_K_M"),
                latency_seconds=result.get("latency_seconds", 0.0)
            )

            return Response({
                "session_id": str(session.id),
                "session_title": session.title,
                "message_id": assistant_msg.id,
                "active_file_context": get_session_active_file_context(session, request.user),
                "query": query,
                "answer": assistant_msg.content,
                "response_levels": response_levels,
                "evidence_and_sources": evidence_and_sources,
                "kg_path": kg_path,
                "claims_mapping": claims_mapping,
                "intent_category": assistant_msg.intent_category,
                "retrieval_method": assistant_msg.retrieval_method,
                "evidence_chunks": assistant_msg.evidence_chunks,
                "knowledge_paths": assistant_msg.knowledge_paths,
                "sources": assistant_msg.sources,
                "model_used": assistant_msg.model_used,
                "latency_seconds": assistant_msg.latency_seconds,
                "created_at": assistant_msg.created_at
            }, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error("ChatQueryEndpoint execution error: %s", str(e), exc_info=True)
            return Response({
                "error": "Assistant processing error",
                "message": f"Assistant Error: {str(e)}",
                "details": str(e)
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class SessionListEndpoint(APIView):
    """
    GET /api/v1/knowledge-assistant/sessions/
    POST /api/v1/knowledge-assistant/sessions/
    Retrieves all conversation sessions or creates a new clean session for the active user.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        sessions = AssistantSession.objects.filter(user=request.user).order_by('-updated_at')
        serializer = AssistantSessionListSerializer(sessions, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        title = request.data.get('title', 'New Conversation')
        session = AssistantSession.objects.create(user=request.user, title=title)
        serializer = AssistantSessionSerializer(session)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class SessionDetailEndpoint(APIView):
    """
    GET /api/v1/knowledge-assistant/sessions/<uuid:session_id>/
    DELETE /api/v1/knowledge-assistant/sessions/<uuid:session_id>/
    Retrieves or deletes a specific conversation session.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, session_id):
        session = AssistantSession.objects.filter(id=session_id, user=request.user).first()
        if not session:
            return Response({"error": "Conversation session not found."}, status=status.HTTP_404_NOT_FOUND)

        serializer = AssistantSessionSerializer(session)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def delete(self, request, session_id):
        session = AssistantSession.objects.filter(id=session_id, user=request.user).first()
        if not session:
            return Response({"error": "Conversation session not found."}, status=status.HTTP_404_NOT_FOUND)

        # Deletes session & messages ONLY (leaving documents, FAISS, KnowledgeRecords, and KG untouched)
        session.delete()
        return Response({
            "status": "SUCCESS",
            "message": f"Conversation '{session_id}' deleted successfully.",
            "session_id": str(session_id)
        }, status=status.HTTP_200_OK)


class SessionFileContextEndpoint(APIView):
    """
    POST /api/v1/knowledge-assistant/sessions/<uuid:session_id>/file-context/
    Sets, replaces, or clears the active file context for a specific conversation.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, session_id):
        session = AssistantSession.objects.filter(id=session_id, user=request.user).first()
        if not session:
            return Response({"error": "Conversation session not found."}, status=status.HTTP_404_NOT_FOUND)

        action = (request.data.get('action') or '').strip().lower()
        if action == 'clear':
            set_session_file_context(session, None)
            return Response({"active_file_context": None, "message": "File context removed."}, status=status.HTTP_200_OK)

        file_path = (request.data.get('file_path') or '').strip()
        document_id = request.data.get('document_id')
        if not file_path and not document_id:
            return Response({"error": "Provide file_path, document_id, or action='clear'."}, status=status.HTTP_400_BAD_REQUEST)

        orch = DynamicKnowledgeOrchestrator()
        matched_docs, _ = orch._resolve_target_documents(
            file_path or '', user=request.user, session=session, document_id=document_id
        )
        if not matched_docs:
            return Response({
                "error": "File not found or unauthorized",
                "message": f"Could not resolve an accessible active file for '{file_path or document_id}'.",
            }, status=status.HTTP_404_NOT_FOUND)

        ctx = set_session_file_context(session, matched_docs[0])
        return Response({"active_file_context": ctx, "message": f"File context set to {ctx['title']}."}, status=status.HTTP_200_OK)


class ChatHistoryEndpoint(APIView):
    """
    GET /api/v1/knowledge-assistant/history/
    Retrieves all conversation sessions with full message lists for the active user.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        sessions = AssistantSession.objects.filter(user=request.user).order_by('-updated_at')
        serializer = AssistantSessionSerializer(sessions, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class ReindexDatasetEndpoint(APIView):
    """
    POST /api/v1/knowledge-assistant/reindex/
    Triggers re-indexing of all 18 enterprise datasets into FAISS and Universal Knowledge Graph.
    """
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        rag = SemanticRAGService()
        rag.initialize_embeddings()

        kg = UniversalKnowledgeGraphService()
        kg.initialize_graph(force_rebuild=True)

        return Response({
            "status": "SUCCESS",
            "message": "Universal Enterprise Knowledge Base re-indexed successfully.",
            "vector_chunks": rag.index.ntotal if rag.index else 0,
            "graph_nodes": kg.graph.number_of_nodes() if kg.graph else 0,
            "graph_edges": kg.graph.number_of_edges() if kg.graph else 0
        }, status=status.HTTP_200_OK)


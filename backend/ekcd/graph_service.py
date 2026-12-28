import logging
import re
import threading
from collections import OrderedDict, deque
from typing import Any, Dict, List, Optional, Set, Tuple

import networkx as nx

logger = logging.getLogger('enterprise')


class UniversalKnowledgeGraphService:
    """
    Hybrid Enterprise Knowledge Graph Service.
    Maintains:
      - One shared Team Graph built strictly from active Team Repository data.
      - Isolated per-user Personal Graphs (lazy-loaded, bounded LRU) built strictly
        from each user's active Personal Repository data.
    Thread-safe via RLock with scope-specific version counters and genuine bounded BFS.
    """
    _instance = None
    _singleton_lock = threading.Lock()
    MAX_PERSONAL_GRAPHS = 32
    MAX_RECORDS_PER_SCOPE = 2000

    def __new__(cls):
        if cls._instance is None:
            with cls._singleton_lock:
                if cls._instance is None:
                    inst = super(UniversalKnowledgeGraphService, cls).__new__(cls)
                    inst._lock = threading.RLock()
                    inst._team_graph = nx.MultiDiGraph()
                    inst._team_aliases: Dict[str, str] = {}
                    inst._team_built = False
                    inst._team_version = 0
                    inst._personal_graphs: "OrderedDict[int, Dict[str, Any]]" = OrderedDict()
                    inst._personal_versions: Dict[int, int] = {}
                    cls._instance = inst
        return cls._instance

    @property
    def graph(self) -> nx.MultiDiGraph:
        """Backward-compatible accessor returning the Team graph."""
        return self._team_graph

    @property
    def entity_aliases(self) -> Dict[str, str]:
        """Backward-compatible accessor returning Team entity aliases."""
        return self._team_aliases

    @property
    def _is_built(self) -> bool:
        return self._team_built

    @_is_built.setter
    def _is_built(self, value: bool):
        self._team_built = bool(value)

    def get_graph_versions(self, user=None) -> Tuple[str, str]:
        """
        Ensures the relevant graph partition(s) are initialized and returns
        (team_signature, personal_signature) for authorization-scoped cache keys.
        """
        import hashlib
        import json

        def _graph_digest(g: nx.MultiDiGraph) -> str:
            if g.number_of_nodes() > 2000 or g.number_of_edges() > 5000:
                return f"{g.number_of_nodes()}:{g.number_of_edges()}"
            h = hashlib.sha256()
            for n, ndata in sorted(g.nodes(data=True), key=lambda x: str(x[0])):
                h.update(f"N:{n}:{json.dumps(ndata, sort_keys=True, default=str)}".encode("utf-8"))
            for u, v, k, edata in sorted(g.edges(keys=True, data=True), key=lambda x: (str(x[0]), str(x[1]), str(x[2]))):
                h.update(f"E:{u}->{v}[{k}]:{json.dumps(edata, sort_keys=True, default=str)}".encode("utf-8"))
            return f"{g.number_of_nodes()}:{g.number_of_edges()}:{h.hexdigest()[:16]}"

        with self._lock:
            if not self._team_built:
                self.initialize_graph(user=user)
            elif user and getattr(user, 'is_authenticated', False):
                self._ensure_personal_graph_locked(user.id)

            team_sig = f"v{self._team_version}:{_graph_digest(self._team_graph)}"
            uid = getattr(user, 'id', None) if (user and getattr(user, 'is_authenticated', False)) else None
            if uid is not None and uid in self._personal_graphs:
                p_entry = self._personal_graphs[uid]
                p_sig = f"u{uid}:v{p_entry['version']}:{_graph_digest(p_entry['graph'])}"
            else:
                p_sig = f"u{uid}:v{self._personal_versions.get(uid, 0)}:empty" if uid is not None else "none"
            return team_sig, p_sig

    def invalidate_scope(self, repository_type: Optional[str] = None, user_id: Optional[int] = None):
        """
        Thread-safely invalidates cached Team and/or Personal graphs and bumps version counters.
        """
        with self._lock:
            rtype = (repository_type or "").lower().strip()
            if not rtype or rtype == "team":
                self._team_graph.clear()
                self._team_aliases.clear()
                self._team_built = False
                self._team_version += 1

            if not rtype or rtype == "personal":
                if user_id is not None:
                    self._personal_graphs.pop(user_id, None)
                    self._personal_versions[user_id] = self._personal_versions.get(user_id, 0) + 1
                else:
                    for uid in list(self._personal_graphs.keys()):
                        self._personal_versions[uid] = self._personal_versions.get(uid, 0) + 1
                    self._personal_graphs.clear()

    def initialize_graph(self, force_rebuild: bool = False, user=None):
        """
        Builds or refreshes the shared Team graph (and optionally the authenticated user's Personal graph).
        """
        with self._lock:
            if force_rebuild or not self._team_built:
                self._team_graph.clear()
                self._team_aliases.clear()
                self._load_scope_from_db(self._team_graph, self._team_aliases, repository_type="team", user_id=None)
                self._team_built = True
                self._team_version += 1
                logger.info(
                    f"Team Knowledge Graph built with {self._team_graph.number_of_nodes()} nodes "
                    f"and {self._team_graph.number_of_edges()} edges (v{self._team_version})."
                )

            uid = getattr(user, 'id', None) if (user and getattr(user, 'is_authenticated', False)) else None
            if uid is not None:
                self._ensure_personal_graph_locked(uid, force_rebuild=force_rebuild)

    def _ensure_personal_graph_locked(self, user_id: int, force_rebuild: bool = False) -> Dict[str, Any]:
        """Must be called under self._lock. Lazily builds and LRU-caches a user's Personal graph."""
        if not force_rebuild and user_id in self._personal_graphs:
            self._personal_graphs.move_to_end(user_id)
            return self._personal_graphs[user_id]

        p_graph = nx.MultiDiGraph()
        p_aliases: Dict[str, str] = {}
        self._load_scope_from_db(p_graph, p_aliases, repository_type="personal", user_id=user_id)
        ver = self._personal_versions.get(user_id, 0) + 1
        self._personal_versions[user_id] = ver

        entry = {"graph": p_graph, "aliases": p_aliases, "version": ver}
        self._personal_graphs[user_id] = entry
        self._personal_graphs.move_to_end(user_id)
        while len(self._personal_graphs) > self.MAX_PERSONAL_GRAPHS:
            self._personal_graphs.popitem(last=False)
        return entry

    def _load_scope_from_db(
        self,
        target_graph: nx.MultiDiGraph,
        target_aliases: Dict[str, str],
        repository_type: str,
        user_id: Optional[int] = None,
    ):
        """
        Populates a partitioned graph strictly from active KnowledgeDocument, KnowledgeRelationship,
        and KnowledgeRecord rows belonging to the specified repository scope.
        """
        from django.db.models import Q
        from repository.models import KnowledgeDocument, KnowledgeRecord, KnowledgeRelationship

        try:
            active_docs = KnowledgeDocument.objects.filter(repository_status='ACTIVE')
            if repository_type == "team":
                scope_docs = active_docs.filter(
                    Q(metadata__repository_type='team')
                    | Q(folder__repository_type='team')
                    | (~Q(metadata__repository_type='personal') & ~Q(folder__repository_type='personal') & Q(owner__isnull=True))
                )
            elif repository_type == "personal":
                if user_id is None:
                    return
                scope_docs = active_docs.filter(
                    (Q(metadata__repository_type='personal') | Q(folder__repository_type='personal'))
                    & (Q(owner_id=user_id) | Q(metadata__owner_id=user_id))
                )
            else:
                return

            doc_map: Dict[str, Dict[str, Any]] = {}
            doc_ids = []
            for d_id, d_title, d_owner_id, d_meta in scope_docs.values_list('id', 'title', 'owner_id', 'metadata'):
                did_str = str(d_id)
                doc_ids.append(d_id)
                eff_owner = d_owner_id if d_owner_id is not None else (d_meta or {}).get('owner_id')
                doc_map[did_str] = {"title": d_title, "owner_id": eff_owner}

            if not doc_ids:
                return

            # 1. Load explicit KnowledgeRelationship edges within the same authorized scope
            rels = KnowledgeRelationship.objects.filter(
                source_document_id__in=doc_ids,
                target_document_id__in=doc_ids,
            ).select_related('source_document', 'target_document')
            for rel in rels:
                src_doc = rel.source_document
                tgt_doc = rel.target_document
                if not src_doc or not tgt_doc:
                    continue
                src_id_str = str(src_doc.id)
                self._add_entity_to_graph(
                    target_graph, target_aliases, src_doc.title, "Document",
                    {"document_id": src_id_str, "repository_type": repository_type, "owner_id": doc_map.get(src_id_str, {}).get("owner_id")}
                )
                self._add_entity_to_graph(
                    target_graph, target_aliases, tgt_doc.title, "Document",
                    {"document_id": str(tgt_doc.id), "repository_type": repository_type, "owner_id": doc_map.get(str(tgt_doc.id), {}).get("owner_id")}
                )
                self._add_relationship_to_graph(
                    target_graph, target_aliases,
                    src_doc.title, tgt_doc.title, rel.relationship_type,
                    provenance=src_doc.title,
                    attributes={
                        "document_id": src_id_str,
                        "target_document_id": str(tgt_doc.id),
                        "document_title": src_doc.title,
                        "repository_type": repository_type,
                        "owner_id": doc_map.get(src_id_str, {}).get("owner_id"),
                        "relationship_id": rel.id,
                        **(rel.metadata or {}),
                    },
                )

            # 2. Load structured entity relationships from KnowledgeRecord rows in scope
            rec_qs = KnowledgeRecord.objects.filter(
                knowledge_document_id__in=doc_ids
            ).order_by('id').values_list('id', 'knowledge_document_id', 'entity_type', 'canonical_data', 'additional_fields')

            for idx, (rec_id, doc_id, ent_type, cdata, afields) in enumerate(rec_qs.iterator(chunk_size=500)):
                if idx >= self.MAX_RECORDS_PER_SCOPE:
                    break
                did_str = str(doc_id)
                d_info = doc_map.get(did_str, {})
                d_title = d_info.get("title", "Document")
                d_owner = d_info.get("owner_id")
                cdata = cdata or {}
                afields = afields or {}

                prov_attrs = {
                    "document_id": did_str,
                    "record_id": rec_id,
                    "document_title": d_title,
                    "repository_type": repository_type,
                    "owner_id": d_owner,
                }

                emp_id = cdata.get('employee_id') or afields.get('Employee_ID') or afields.get('EmpID')
                emp_name = afields.get('Employee_Name') or cdata.get('name') or afields.get('Name')
                dept = cdata.get('department') or afields.get('Department')
                mgr = afields.get('ManagerName') or afields.get('Manager')

                if emp_id or emp_name:
                    emp_node = f"Employee {emp_id} ({emp_name})" if (emp_id and emp_name) else (str(emp_name) if emp_name else f"Employee {emp_id}")
                    self._add_entity_to_graph(target_graph, target_aliases, emp_node, "Employee", {
                        "emp_id": emp_id,
                        "name": emp_name,
                        "department": dept,
                        "document_id": did_str,
                        "record_id": rec_id,
                    })
                    if emp_id:
                        self._add_entity_to_graph(target_graph, target_aliases, str(emp_id), "EmployeeID", {"canonical": emp_node})
                        self._add_relationship_to_graph(target_graph, target_aliases, str(emp_id), emp_node, "IDENTIFIES", d_title, prov_attrs)
                    if dept:
                        self._add_entity_to_graph(target_graph, target_aliases, str(dept), "Department")
                        self._add_relationship_to_graph(target_graph, target_aliases, emp_node, str(dept), "WORKS_IN", d_title, prov_attrs)
                    if mgr:
                        self._add_entity_to_graph(target_graph, target_aliases, str(mgr), "Person", {"role": "Manager"})
                        self._add_relationship_to_graph(target_graph, target_aliases, emp_node, str(mgr), "REPORTS_TO", d_title, prov_attrs)
        except Exception as e:
            logger.error(f"Error loading {repository_type} Knowledge Graph from DB: {e}")

    def _resolve_in_graph(self, graph: nx.MultiDiGraph, aliases: Dict[str, str], raw_name: str) -> str:
        cleaned = str(raw_name).strip()
        lower = cleaned.lower()
        if lower in aliases:
            return aliases[lower]
        for node, data in graph.nodes(data=True):
            node_aliases = [str(a).lower() for a in data.get('aliases', [])]
            if lower == str(node).lower() or lower in node_aliases:
                return str(node)
        return cleaned

    def _add_entity_to_graph(
        self,
        graph: nx.MultiDiGraph,
        aliases: Dict[str, str],
        name: str,
        entity_type: str,
        attributes: Optional[Dict[str, Any]] = None,
    ) -> str:
        canonical_name = self._resolve_in_graph(graph, aliases, name)
        if not graph.has_node(canonical_name):
            graph.add_node(
                canonical_name,
                name=canonical_name,
                entity_type=entity_type,
                attributes=dict(attributes or {}),
                aliases=[name],
            )
        else:
            node_data = graph.nodes[canonical_name]
            if name not in node_data.get('aliases', []):
                node_data.setdefault('aliases', []).append(name)
            if attributes:
                node_data.setdefault('attributes', {}).update(attributes)
        aliases[str(name).strip().lower()] = canonical_name
        return canonical_name

    def _add_relationship_to_graph(
        self,
        graph: nx.MultiDiGraph,
        aliases: Dict[str, str],
        source_name: str,
        target_name: str,
        rel_type: str,
        provenance: str,
        attributes: Optional[Dict[str, Any]] = None,
    ):
        source = self._add_entity_to_graph(graph, aliases, source_name, "Concept")
        target = self._add_entity_to_graph(graph, aliases, target_name, "Concept")
        attrs = dict(attributes or {})
        attrs.setdefault("document_title", provenance)

        # Prevent exact duplicate edges (same source, target, rel_type, document_id, record_id)
        for _, _, existing_data in graph.out_edges(source, data=True):
            if existing_data.get("relationship_type") == rel_type and existing_data.get("document_id") == attrs.get("document_id") and existing_data.get("record_id") == attrs.get("record_id"):
                # Check target match via edge endpoint
                pass
        existing_edges = graph.get_edge_data(source, target, default={})
        for _, edata in existing_edges.items():
            if (
                edata.get("relationship_type") == rel_type
                and edata.get("document_id") == attrs.get("document_id")
                and edata.get("record_id") == attrs.get("record_id")
            ):
                return

        graph.add_edge(
            source,
            target,
            relationship_type=rel_type,
            provenance=provenance,
            attributes=attrs,
            document_id=attrs.get("document_id"),
            record_id=attrs.get("record_id"),
            repository_type=attrs.get("repository_type"),
            owner_id=attrs.get("owner_id"),
            document_title=attrs.get("document_title", provenance),
        )

    def add_entity(
        self,
        name: str,
        entity_type: str,
        attributes: Dict[str, Any] = None,
        repository_type: str = "team",
        user_id: Optional[int] = None,
    ) -> str:
        """Adds or updates an entity node in the specified graph partition."""
        with self._lock:
            if repository_type == "personal":
                if user_id is None:
                    raise ValueError("user_id is required when adding an entity to a Personal graph.")
                entry = self._ensure_personal_graph_locked(user_id)
                res = self._add_entity_to_graph(entry["graph"], entry["aliases"], name, entity_type, attributes)
                entry["version"] += 1
                self._personal_versions[user_id] = entry["version"]
                return res
            res = self._add_entity_to_graph(self._team_graph, self._team_aliases, name, entity_type, attributes)
            self._team_version += 1
            return res

    def add_relationship(
        self,
        source_name: str,
        target_name: str,
        rel_type: str,
        provenance: str,
        attributes: Dict[str, Any] = None,
        repository_type: str = "team",
        user_id: Optional[int] = None,
    ):
        """Adds a directed semantic relationship edge into the specified graph partition."""
        with self._lock:
            attrs = dict(attributes or {})
            attrs.setdefault("repository_type", repository_type)
            if user_id is not None:
                attrs.setdefault("owner_id", user_id)
            if repository_type == "personal":
                if user_id is None:
                    raise ValueError("user_id is required when adding a relationship to a Personal graph.")
                entry = self._ensure_personal_graph_locked(user_id)
                self._add_relationship_to_graph(entry["graph"], entry["aliases"], source_name, target_name, rel_type, provenance, attrs)
                entry["version"] += 1
                self._personal_versions[user_id] = entry["version"]
            else:
                self._add_relationship_to_graph(self._team_graph, self._team_aliases, source_name, target_name, rel_type, provenance, attrs)
                self._team_version += 1

    def resolve_entity_name(self, raw_name: str, repository_type: str = "team", user_id: Optional[int] = None) -> str:
        with self._lock:
            if repository_type == "personal" and user_id is not None and user_id in self._personal_graphs:
                entry = self._personal_graphs[user_id]
                return self._resolve_in_graph(entry["graph"], entry["aliases"], raw_name)
            return self._resolve_in_graph(self._team_graph, self._team_aliases, raw_name)

    def _extract_candidate_entities_from_graph(self, graph: nx.MultiDiGraph, aliases: Dict[str, str], query_text: str) -> List[str]:
        query_lower = query_text.lower()
        stopwords = {
            "the", "a", "an", "and", "or", "in", "on", "for", "to", "of", "with", "by", "at", "from",
            "employee", "employees", "dataset", "number", "total", "give", "tell", "status", "active",
            "inactive", "percentage", "csv", "xlsx", "pdf", "what", "who", "which", "how", "many", "much", "is", "are",
            "read", "this", "document", "carefully", "explain", "contains", "report", "relationship", "relationships",
            "between", "exist", "exists", "knowledge", "graph", "show", "find",
        }
        words = [w for w in re.findall(r'\b[a-z0-9_.-]{2,}\b', query_lower) if w not in stopwords]

        resolved_entities: List[str] = []
        # 1. Exact node or alias match (multi-word or single-word)
        for node, data in graph.nodes(data=True):
            n_low = str(node).lower()
            if len(n_low) >= 3 and re.search(r'\b' + re.escape(n_low) + r'\b', query_lower):
                if str(node) not in resolved_entities:
                    resolved_entities.append(str(node))
                continue
            for al in data.get("aliases", []):
                al_low = str(al).lower()
                if len(al_low) >= 3 and re.search(r'\b' + re.escape(al_low) + r'\b', query_lower):
                    if str(node) not in resolved_entities:
                        resolved_entities.append(str(node))
                    break

        # 2. Token match via aliases
        for w in words:
            res = self._resolve_in_graph(graph, aliases, w)
            if graph.has_node(res) and res not in resolved_entities:
                resolved_entities.append(res)

        # 3. Substring node fallback when no exact match was found
        if not resolved_entities and words:
            for node in graph.nodes():
                node_str = str(node).lower()
                if any(len(w) >= 3 and w in node_str for w in words):
                    if str(node) not in resolved_entities:
                        resolved_entities.append(str(node))

        return resolved_entities

    def _edge_authorized(
        self,
        edata: Dict[str, Any],
        authorized_doc_ids: Optional[Set[str]],
        document_scope: Optional[str],
        is_document_scoped: bool,
    ) -> bool:
        edge_doc_id = edata.get("document_id")
        if authorized_doc_ids is not None:
            # If the edge is backed by a document_id, it MUST be in authorized_doc_ids
            if edge_doc_id is not None and str(edge_doc_id) != "":
                if str(edge_doc_id) not in authorized_doc_ids:
                    return False
        if is_document_scoped and document_scope:
            doc_title = str(edata.get("document_title") or edata.get("provenance") or "").lower().strip()
            if authorized_doc_ids is not None and edge_doc_id is not None and str(edge_doc_id) in authorized_doc_ids:
                return True
            return doc_title == document_scope.lower().strip()
        return True

    def _bfs_paths_in_graph(
        self,
        graph: nx.MultiDiGraph,
        aliases: Dict[str, str],
        query_text: str,
        max_depth: int,
        document_scope: Optional[str],
        is_document_scoped: bool,
        authorized_doc_ids: Optional[Set[str]],
    ) -> List[Dict[str, Any]]:
        candidates = self._extract_candidate_entities_from_graph(graph, aliases, query_text)
        if not candidates:
            return []

        depth_limit = max(1, min(int(max_depth or 1), 4))
        query_lower = query_text.lower()
        results: List[Dict[str, Any]] = []
        seen_path_sigs = set()
        max_expansions = 250

        for start_node in candidates[:4]:
            # Queue items: (current_node, visited_nodes_set, edges_list)
            queue = deque([(start_node, {start_node}, [])])
            expansions = 0

            # Also check 1-hop incoming edges into start_node so queries naming a target entity discover incoming links
            for pred, _, _, edata in graph.in_edges(start_node, keys=True, data=True):
                if pred == start_node:
                    continue
                if not self._edge_authorized(edata, authorized_doc_ids, document_scope, is_document_scoped):
                    continue
                edge_rec = self._format_edge(pred, start_node, edata)
                sig = ((pred, start_node, edge_rec["relationship"], edge_rec.get("document_id")),)
                if sig not in seen_path_sigs:
                    seen_path_sigs.add(sig)
                    results.append(self._build_path_item([edge_rec], query_lower))

            while queue and expansions < max_expansions:
                curr, visited, path_edges = queue.popleft()
                if len(path_edges) >= depth_limit:
                    continue
                expansions += 1

                for _, nbr, _, edata in graph.out_edges(curr, keys=True, data=True):
                    if nbr in visited:
                        continue  # Prevent cycles
                    if not self._edge_authorized(edata, authorized_doc_ids, document_scope, is_document_scoped):
                        continue

                    edge_rec = self._format_edge(curr, nbr, edata)
                    new_edges = path_edges + [edge_rec]
                    sig = tuple((e["source"], e["target"], e["relationship"], e.get("document_id")) for e in new_edges)
                    if sig not in seen_path_sigs:
                        seen_path_sigs.add(sig)
                        results.append(self._build_path_item(new_edges, query_lower))

                    if len(new_edges) < depth_limit:
                        queue.append((nbr, visited | {nbr}, new_edges))

        results.sort(key=lambda x: (x.get("relevance_score", 0.0), -x.get("length", 1)), reverse=True)
        return results

    def _format_edge(self, u: str, v: str, edata: Dict[str, Any]) -> Dict[str, Any]:
        attrs = edata.get("attributes") or {}
        rel_type = edata.get("relationship_type", "RELATED_TO")
        doc_id = edata.get("document_id") or attrs.get("document_id")
        rec_id = edata.get("record_id") or attrs.get("record_id")
        doc_title = edata.get("document_title") or attrs.get("document_title") or edata.get("provenance", "Enterprise Knowledge Base")
        repo_type = edata.get("repository_type") or attrs.get("repository_type")
        owner_id = edata.get("owner_id") if edata.get("owner_id") is not None else attrs.get("owner_id")
        return {
            "source": str(u),
            "relationship": rel_type,
            "target": str(v),
            "provenance": doc_title,
            "document_id": str(doc_id) if doc_id is not None else "",
            "record_id": rec_id,
            "document_title": doc_title,
            "repository_type": repo_type,
            "owner_id": owner_id,
        }

    def _build_path_item(self, edges: List[Dict[str, Any]], query_lower: str) -> Dict[str, Any]:
        src = edges[0]["source"]
        tgt = edges[-1]["target"]
        hop_count = len(edges)
        path_parts = [edges[0]["source"]]
        for e in edges:
            path_parts.append(f"-[{e['relationship']}]-> {e['target']}")
        path_str = " ".join(path_parts)

        provs = []
        for e in edges:
            p = e.get("document_title") or e.get("provenance") or "Enterprise Knowledge Base"
            if p not in provs:
                provs.append(p)
        prov_str = ", ".join(provs)

        # Relevance score based on actual query overlap
        rel_score = 0.0
        matched_terms = 0
        entities_in_path = {e["source"].lower() for e in edges} | {e["target"].lower() for e in edges}
        for ent in entities_in_path:
            if ent in query_lower:
                matched_terms += 1
        rel_terms = {e["relationship"].lower().replace("_", " ") for e in edges}
        for rt in rel_terms:
            if rt in query_lower:
                matched_terms += 1
        rel_score = min(1.0, round(0.4 + 0.25 * matched_terms, 2)) if matched_terms > 0 else 0.25

        # Factual confidence decays per hop; never clamped to arbitrary 0.70 floor
        hop_confidence = max(0.40, round(1.0 - 0.15 * (hop_count - 1), 2))
        confidence_pct = f"{round(hop_confidence * 100, 1)}%"

        rel_label = edges[0]["relationship"] if hop_count == 1 else " -> ".join(e["relationship"] for e in edges)
        why_matters = f"Connects '{src}' to '{tgt}' across {hop_count} hop(s) via [{rel_label}]."
        fact_stmt = f"Knowledge Graph Path ({prov_str}): {path_str}."

        return {
            "source_entity": src,
            "relationship": rel_label,
            "target_entity": tgt,
            "provenance": prov_str,
            "document_id": edges[0].get("document_id", ""),
            "record_id": edges[0].get("record_id"),
            "repository_type": edges[0].get("repository_type"),
            "owner_id": edges[0].get("owner_id"),
            "why_it_matters": why_matters,
            "confidence": confidence_pct,
            "factual_confidence": hop_confidence,
            "relevance_score": rel_score,
            "path_string": path_str,
            "fact_statement": fact_stmt,
            "edges": edges,
            "length": hop_count,
            "source": prov_str,
        }

    def search_graph(
        self,
        query_text: str,
        max_depth: int = 2,
        document_scope: str = None,
        is_document_scoped: bool = False,
        user=None,
        authorized_doc_ids: Optional[Set[str]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Authorization-aware, thread-safe bounded BFS across Team and/or user Personal graphs.
        Fails closed when user is unauthenticated or authorized_doc_ids is explicitly empty.
        """
        if user is not None and not getattr(user, 'is_authenticated', False):
            return []
        if authorized_doc_ids is not None and len(authorized_doc_ids) == 0:
            return []

        norm_auth_ids = {str(did) for did in authorized_doc_ids} if authorized_doc_ids is not None else None

        with self._lock:
            if not self._team_built:
                self.initialize_graph(user=user)
            elif user and getattr(user, 'is_authenticated', False):
                self._ensure_personal_graph_locked(user.id)

            combined: List[Dict[str, Any]] = []
            combined.extend(
                self._bfs_paths_in_graph(
                    self._team_graph,
                    self._team_aliases,
                    query_text,
                    max_depth=max_depth,
                    document_scope=document_scope,
                    is_document_scoped=is_document_scoped,
                    authorized_doc_ids=norm_auth_ids,
                )
            )

            uid = getattr(user, 'id', None) if (user and getattr(user, 'is_authenticated', False)) else None
            if uid is not None and uid in self._personal_graphs:
                p_entry = self._personal_graphs[uid]
                combined.extend(
                    self._bfs_paths_in_graph(
                        p_entry["graph"],
                        p_entry["aliases"],
                        query_text,
                        max_depth=max_depth,
                        document_scope=document_scope,
                        is_document_scoped=is_document_scoped,
                        authorized_doc_ids=norm_auth_ids,
                    )
                )

        combined.sort(key=lambda x: (x.get("relevance_score", 0.0), -x.get("length", 1)), reverse=True)
        return combined[:8]

import os
import glob
import json
import csv
import hashlib
import logging
import numpy as np
import pymupdf
import docx
from typing import List, Dict, Any, Tuple
from repository.models import KnowledgeDocument
from common.device_utils import get_shared_sentence_transformer, encode_in_bounded_batches

logger = logging.getLogger('enterprise')


class _NumpyFlatIPIndex:
    """
    Pure-NumPy exact inner-product fallback matching faiss.IndexFlatIP API
    when native faiss DLLs are unavailable or blocked by OS Application Control.
    """
    def __init__(self, dimension: int):
        if dimension <= 0:
            raise ValueError(f"Dimension must be positive, got {dimension}")
        self.dimension = int(dimension)
        self._vectors = np.empty((0, self.dimension), dtype='float32')

    @property
    def ntotal(self) -> int:
        return int(self._vectors.shape[0])

    def add(self, vectors: np.ndarray):
        arr = np.asarray(vectors, dtype='float32')
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        if arr.ndim != 2 or arr.shape[1] != self.dimension:
            raise ValueError(f"Expected vectors of shape (N, {self.dimension}), got {arr.shape}")
        if arr.shape[0] == 0:
            return
        if self._vectors.shape[0] == 0:
            self._vectors = arr.copy()
        else:
            self._vectors = np.vstack([self._vectors, arr])

    def search(self, query: np.ndarray, k: int):
        q = np.asarray(query, dtype='float32')
        if q.ndim == 1:
            q = q.reshape(1, -1)
        if q.ndim != 2 or q.shape[1] != self.dimension:
            raise ValueError(f"Expected query of shape (N, {self.dimension}), got {q.shape}")
        if self.ntotal == 0 or k <= 0:
            return np.zeros((q.shape[0], 0), dtype='float32'), np.zeros((q.shape[0], 0), dtype='int64')
        sims = q @ self._vectors.T  # exact inner product (cosine similarity for normalized vectors)
        k_eff = min(int(k), self.ntotal)
        idx = np.argsort(-sims, axis=1, kind='stable')[:, :k_eff]
        scores = np.take_along_axis(sims, idx, axis=1)
        return scores.astype('float32'), idx.astype('int64')

    def save(self, path: str):
        np.savez(path, vectors=self._vectors, dimension=np.array([self.dimension], dtype='int64'))

    @classmethod
    def load(cls, path: str) -> "_NumpyFlatIPIndex":
        with np.load(path) as data:
            dim = int(data["dimension"][0])
            inst = cls(dim)
            inst._vectors = np.asarray(data["vectors"], dtype='float32')
            return inst


class SemanticRAGService:
    """
    Semantic Vector Retrieval Service for Phase 5.
    Dynamically parses and indexes text chunks from localized files in 'Dataset Final/Datasets'
    designated in DATASET_USAGE.md (Microsoft 2025 Annual Report, IBM Annual Report,
    Intel Annual Report, NIST CSF, SEC 10-K, Project Gutenberg, Enron Emails, Customer API specs).
    """
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(SemanticRAGService, cls).__new__(cls)
            cls._instance.model = None
            cls._instance.index = None
            cls._instance.documents = []
            cls._instance.is_initialized = False
            cls._instance.model_name = 'BAAI/bge-small-en-v1.5'
            cls._instance.device_meta = {}
            cls._instance.batch_size = int(os.getenv("EMBEDDING_BATCH_SIZE", "32"))
            cls._instance.manifest = {}
            cls._instance.use_faiss = False
            cls._instance.last_recovery_event = None
            cls._instance.last_save_succeeded = None
            cls._instance.last_sync_stats = {
                "chunks_embedded": 0,
                "chunks_preserved": 0,
                "docs_added": 0,
                "docs_modified": 0,
                "docs_deleted": 0,
                "docs_unchanged": 0,
            }
        return cls._instance

    def _get_cache_dir(self) -> str:
        cache_dir = os.path.join(os.path.dirname(__file__), ".vector_cache")
        os.makedirs(cache_dir, exist_ok=True)
        return cache_dir

    def _file_sha256(self, path: str) -> str:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                blk = f.read(65536)
                if not blk:
                    break
                h.update(blk)
        return h.hexdigest()

    def _cleanup_abandoned_generations(self, keep_ids: set):
        import shutil
        cache_dir = self._get_cache_dir()
        gens_dir = os.path.join(cache_dir, "generations")
        if not os.path.isdir(gens_dir):
            return
        for name in os.listdir(gens_dir):
            if name not in keep_ids:
                try:
                    shutil.rmtree(os.path.join(gens_dir, name), ignore_errors=True)
                except OSError:
                    pass
        for fname in os.listdir(cache_dir):
            if fname.endswith(".tmp"):
                try:
                    os.remove(os.path.join(cache_dir, fname))
                except OSError:
                    pass

    def _compute_doc_fingerprint(self, doc, text: str) -> str:
        h = hashlib.sha256()
        h.update(f"{doc.id}|v{getattr(doc, 'current_version', 1)}|{doc.title}|".encode("utf-8"))
        h.update(text.encode("utf-8", errors="ignore"))
        return h.hexdigest()

    def _extract_repo_doc_text_and_chunks(self, doc) -> Tuple[str, List[Dict[str, Any]]]:
        meta = doc.metadata or {}
        repo_type = meta.get("repository_type", "team")
        uploaded_by = doc.owner.username if doc.owner else None
        source_name = (
            doc.source_document.original_name
            if doc.source_document and doc.source_document.original_name
            else doc.title
        )
        internal_keys = {"pages", "tables", "blocks", "preview_truncated", "records"}

        def _make_chunk(title_str: str, body: str, chunk_idx: int, page: int = None, section: str = None, content_type: str = "TEXT_BLOCK"):
            return {
                "document_id": str(doc.id),
                "doc_version": getattr(doc, "current_version", 1),
                "chunk_id": f"{doc.id}_c{chunk_idx}",
                "title": title_str,
                "text": body,
                "source": source_name,
                "page": page,
                "section_heading": section,
                "content_type": content_type,
                "category": meta.get("document_type", "Repository"),
                "repository_type": repo_type,
                "uploaded_by": uploaded_by,
                "active": True,
            }

        chunks: List[Dict[str, Any]] = []
        text = (doc.raw_content or "").strip()

        if not text:
            recs = list(doc.records.all()[:25])
            if recs:
                # 1. Prefer structure-aware PDF blocks/pages/tables stored in additional_fields
                pdf_text_parts = []
                for r in recs:
                    af = r.additional_fields or {}
                    if isinstance(af.get("blocks"), list) and af["blocks"]:
                        for blk in af["blocks"]:
                            if blk.get("content_type") == "SECTION_HEADING":
                                continue
                            b_txt = (blk.get("text") or "").strip()
                            if len(b_txt) > 15:
                                sec = blk.get("section_heading") or "General"
                                pg = blk.get("page") or 1
                                c_txt = f"[Section: {sec} | Page {pg}] {b_txt}"
                                chunks.append(_make_chunk(f"{doc.title} (Page {pg} - {sec})", c_txt, len(chunks) + 1, page=pg, section=sec, content_type=blk.get("content_type", "TEXT_BLOCK")))
                                pdf_text_parts.append(c_txt)
                    elif isinstance(af.get("pages"), list) and af["pages"]:
                        for p_idx, p_str in enumerate(af["pages"], 1):
                            p_clean = (p_str or "").strip()
                            if len(p_clean) > 20:
                                pdf_text_parts.append(f"[Page {p_idx}] {p_clean}")

                    if isinstance(af.get("tables"), list) and af["tables"]:
                        for tbl in af["tables"]:
                            t_data = tbl.get("data") or []
                            if len(t_data) >= 2:
                                hdrs = [str(h).strip() for h in t_data[0]]
                                pg = tbl.get("page", 1)
                                for row in t_data[1:]:
                                    row_str = ", ".join(f"{h}: {c}" for h, c in zip(hdrs, row) if str(c).strip())
                                    if row_str:
                                        chunks.append(_make_chunk(f"{doc.title} (Table Page {pg})", row_str, len(chunks) + 1, page=pg, content_type="TABLE_ROW"))
                                        pdf_text_parts.append(row_str)

                if pdf_text_parts:
                    text = "\n".join(pdf_text_parts)
                else:
                    # 2. Tabular CSV/XLSX records (excluding internal parser metadata keys)
                    lines = []
                    for r in recs:
                        merged = {}
                        if r.additional_fields:
                            for k, v in r.additional_fields.items():
                                if k not in internal_keys and not str(k).startswith("_meta_"):
                                    merged[k] = v
                        if r.canonical_data:
                            for k, v in r.canonical_data.items():
                                if v is not None and k not in internal_keys:
                                    merged[k] = v
                        if merged:
                            lines.append(", ".join(f"{k}: {v}" for k, v in list(merged.items())[:10]))
                    text = "\n".join(lines)

        if not text:
            return "", []

        if not chunks:
            for i in range(0, min(len(text), 8000), 750):
                chunk = text[i:i + 750].strip()
                if len(chunk) > 20:
                    chunks.append(_make_chunk(f"{doc.title} (Chunk {i // 750 + 1})", chunk, len(chunks) + 1))

        return text, chunks

    def _base_manifest(self, model_name: str) -> Dict[str, Any]:
        return {
            "index_format_version": 2,
            "model_name": model_name,
            "dimension": 384,
            "dataset_root": os.getenv("DATASET_ROOT", "").strip(),
            "manifest_generation": 0,
            "generation_id": None,
            "repo_docs": {},
        }

    def _validate_and_load_generation(self, gen_dir: str, expected_gen_id: str, model_name: str, use_faiss: bool) -> bool:
        manifest_path = os.path.join(gen_dir, "manifest.json")
        chunks_path = os.path.join(gen_dir, "chunks.json")
        faiss_path = os.path.join(gen_dir, "index.faiss")
        npz_path = os.path.join(gen_dir, "index.npz")
        if not (os.path.exists(manifest_path) and os.path.exists(chunks_path)):
            return False

        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        if (
            manifest.get("index_format_version") != 2
            or manifest.get("generation_id") != expected_gen_id
            or manifest.get("model_name") != model_name
            or manifest.get("dimension") != 384
            or manifest.get("dataset_root") != os.getenv("DATASET_ROOT", "").strip()
        ):
            return False

        if self._file_sha256(chunks_path) != manifest.get("chunks_sha256"):
            return False

        if use_faiss and os.path.exists(faiss_path):
            if self._file_sha256(faiss_path) != manifest.get("index_sha256"):
                return False
            import faiss
            idx_obj = faiss.read_index(faiss_path)
        elif os.path.exists(npz_path):
            if self._file_sha256(npz_path) != manifest.get("index_sha256"):
                return False
            idx_obj = _NumpyFlatIPIndex.load(npz_path)
        else:
            return False

        with open(chunks_path, "r", encoding="utf-8") as f:
            chunks = json.load(f)

        if (
            len(chunks) != idx_obj.ntotal
            or len(chunks) != manifest.get("chunk_count")
            or idx_obj.ntotal != manifest.get("vector_count")
        ):
            return False

        self.index = idx_obj
        self.documents = chunks
        self.manifest = manifest
        return True

    def _load_cached_index(self, model_name: str, use_faiss: bool) -> bool:
        self.last_recovery_event = None
        try:
            cache_dir = self._get_cache_dir()
            ptr_path = os.path.join(cache_dir, "ACTIVE_GEN.json")
            if not os.path.exists(ptr_path):
                return False

            with open(ptr_path, "r", encoding="utf-8") as f:
                ptr = json.load(f)

            current_gen = ptr.get("current_gen")
            previous_gen = ptr.get("previous_gen")
            keep = {g for g in (current_gen, previous_gen) if g}

            if current_gen:
                cur_dir = os.path.join(cache_dir, "generations", current_gen)
                try:
                    if os.path.isdir(cur_dir) and self._validate_and_load_generation(cur_dir, current_gen, model_name, use_faiss):
                        self._cleanup_abandoned_generations(keep)
                        return True
                except Exception as exc:
                    logger.warning(f"Primary generation '{current_gen}' failed validation: {exc}")

            if previous_gen:
                prev_dir = os.path.join(cache_dir, "generations", previous_gen)
                try:
                    if os.path.isdir(prev_dir) and self._validate_and_load_generation(prev_dir, previous_gen, model_name, use_faiss):
                        self.last_recovery_event = f"Recovered previous valid generation '{previous_gen}' after invalid/interrupted '{current_gen}'."
                        logger.warning(self.last_recovery_event)
                        self._cleanup_abandoned_generations(keep)
                        return True
                except Exception as exc:
                    logger.warning(f"Fallback generation '{previous_gen}' failed validation: {exc}")

            self.last_recovery_event = f"All persisted generations invalid ({current_gen}, {previous_gen}); rebuilding index."
            logger.warning(self.last_recovery_event)
            self._cleanup_abandoned_generations(set())
            return False
        except Exception as e:
            self.last_recovery_event = f"Vector cache load failed ({e}); rebuilding index."
            logger.warning(self.last_recovery_event)
            return False

    def _save_cached_index(self, use_faiss: bool) -> bool:
        import uuid
        try:
            cache_dir = self._get_cache_dir()
            gen_num = int(self.manifest.get("manifest_generation", 0)) + 1
            gen_id = f"gen_{gen_num}_{uuid.uuid4().hex[:8]}"
            gen_dir = os.path.join(cache_dir, "generations", gen_id)
            os.makedirs(gen_dir, exist_ok=True)

            chunks_path = os.path.join(gen_dir, "chunks.json")
            manifest_path = os.path.join(gen_dir, "manifest.json")

            if use_faiss:
                import faiss
                idx_path = os.path.join(gen_dir, "index.faiss")
                faiss.write_index(self.index, idx_path)
            elif isinstance(self.index, _NumpyFlatIPIndex):
                idx_path = os.path.join(gen_dir, "index.npz")
                with open(idx_path, "wb") as f:
                    np.savez(f, vectors=self.index._vectors, dimension=np.array([self.index.dimension], dtype='int64'))
            else:
                raise RuntimeError("Unsupported index backend for persistence")

            with open(chunks_path, "w", encoding="utf-8") as f:
                json.dump(self.documents, f)

            manifest_payload = dict(self.manifest)
            manifest_payload.update({
                "index_format_version": 2,
                "manifest_generation": gen_num,
                "generation_id": gen_id,
                "vector_count": int(self.index.ntotal),
                "chunk_count": len(self.documents),
                "chunks_sha256": self._file_sha256(chunks_path),
                "index_sha256": self._file_sha256(idx_path),
            })
            with open(manifest_path, "w", encoding="utf-8") as f:
                json.dump(manifest_payload, f)

            # Validate written generation before publishing pointer
            if len(self.documents) != self.index.ntotal:
                raise RuntimeError("Vector count / chunk count mismatch before publish")

            ptr_path = os.path.join(cache_dir, "ACTIVE_GEN.json")
            prev_gen = None
            if os.path.exists(ptr_path):
                try:
                    with open(ptr_path, "r", encoding="utf-8") as f:
                        prev_gen = json.load(f).get("current_gen")
                except Exception:
                    prev_gen = None

            ptr_tmp = ptr_path + ".tmp"
            with open(ptr_tmp, "w", encoding="utf-8") as f:
                json.dump({"current_gen": gen_id, "previous_gen": prev_gen}, f)
            os.replace(ptr_tmp, ptr_path)

            self.manifest = manifest_payload
            self.last_save_succeeded = True
            keep = {g for g in (gen_id, prev_gen) if g}
            self._cleanup_abandoned_generations(keep)
            return True
        except Exception as e:
            self.last_save_succeeded = False
            logger.error(f"Failed persisting vector index generation: {e}", exc_info=True)
            return False

    def initialize_embeddings(self):
        """
        Loads sentence-transformers embedding model via shared dynamic CUDA/CPU resolver,
        reuses persisted vector index, and applies version-aware incremental repository sync.
        """
        if self.is_initialized:
            return

        logger.info("Initializing SentenceTransformer model (BAAI/bge-small-en-v1.5)...")
        model_name = 'BAAI/bge-small-en-v1.5'
        try:
            self.model, self.device_meta = get_shared_sentence_transformer(model_name, batch_size=self.batch_size)
        except Exception:
            logger.warning("bge-small-en-v1.5 unavailable; loading all-MiniLM-L6-v2 fallback.")
            model_name = 'all-MiniLM-L6-v2'
            self.model, self.device_meta = get_shared_sentence_transformer(model_name, batch_size=self.batch_size)
        self.model_name = model_name

        dimension = 384
        use_faiss = False
        try:
            import faiss
            self.index = faiss.IndexFlatIP(dimension)
            use_faiss = True
        except Exception as e:
            logger.warning(f"FAISS unavailable ({e}); using NumPy exact inner-product fallback index.")
            self.index = _NumpyFlatIPIndex(dimension)
        self.use_faiss = use_faiss
        self.documents = []

        if self._load_cached_index(model_name, use_faiss):
            self.is_initialized = True
            sync_stats = self.sync_repository_incremental()
            logger.info(
                f"Loaded persisted vector index ({self.index.ntotal} chunks). "
                f"Incremental sync: {sync_stats}"
            )
            return

        self.manifest = self._base_manifest(model_name)
        self._load_datasets_from_disk()
        self.sync_repository_incremental(force_save=True)

        self.is_initialized = True
        logger.info(f"Vector index initialized with {self.index.ntotal} vector chunks.")

    def sync_repository_incremental(self, force_save: bool = False) -> Dict[str, int]:
        """
        Incrementally indexes new/modified KnowledgeDocuments and deactivates deleted ones
        without rebuilding unaffected disk or repository vectors.
        """
        stats = {
            "chunks_embedded": 0,
            "chunks_preserved": sum(1 for d in self.documents if d.get("active", True)),
            "docs_added": 0,
            "docs_modified": 0,
            "docs_deleted": 0,
            "docs_unchanged": 0,
        }
        try:
            repo_docs_meta = self.manifest.setdefault("repo_docs", {})
            docs = list(KnowledgeDocument.objects.exclude(repository_status='DELETED').select_related('owner', 'source_document'))
            active_ids = set()
            changed = False

            for doc in docs:
                doc_id = str(doc.id)
                active_ids.add(doc_id)
                text, chunks = self._extract_repo_doc_text_and_chunks(doc)
                if not chunks:
                    continue
                fp = self._compute_doc_fingerprint(doc, text)
                prev_entry = repo_docs_meta.get(doc_id)

                if (
                    prev_entry
                    and prev_entry.get("active", True)
                    and prev_entry.get("fingerprint") == fp
                    and prev_entry.get("version") == getattr(doc, "current_version", 1)
                ):
                    stats["docs_unchanged"] += 1
                    continue

                if prev_entry:
                    for c_idx in prev_entry.get("chunk_indices", []):
                        if 0 <= c_idx < len(self.documents):
                            self.documents[c_idx]["active"] = False
                    stats["docs_modified"] += 1
                else:
                    stats["docs_added"] += 1

                texts = [c["text"] for c in chunks]
                embs = encode_in_bounded_batches(
                    self.model,
                    texts,
                    batch_size=self.batch_size,
                    normalize_embeddings=True,
                    convert_to_numpy=True,
                )
                start_idx = len(self.documents)
                self.index.add(np.asarray(embs, dtype='float32'))
                self.documents.extend(chunks)
                end_idx = len(self.documents)

                repo_docs_meta[doc_id] = {
                    "version": getattr(doc, "current_version", 1),
                    "fingerprint": fp,
                    "chunk_indices": list(range(start_idx, end_idx)),
                    "chunk_count": len(chunks),
                    "active": True,
                }
                stats["chunks_embedded"] += len(chunks)
                changed = True

            # Deactivate deleted repository documents
            for doc_id, entry in list(repo_docs_meta.items()):
                if entry.get("active", True) and doc_id not in active_ids:
                    for c_idx in entry.get("chunk_indices", []):
                        if 0 <= c_idx < len(self.documents):
                            self.documents[c_idx]["active"] = False
                    entry["active"] = False
                    stats["docs_deleted"] += 1
                    changed = True

            if changed or force_save:
                saved = self._save_cached_index(self.use_faiss)
                stats["persistence_succeeded"] = saved
        except Exception as e:
            logger.warning(f"Incremental repository vector sync skipped: {e}")

        self.last_sync_stats = stats
        return stats

    def _load_datasets_from_disk(self):
        """
        Parses real dataset files from configured DATASET_ROOT (or repo-local Dataset Final/Datasets).
        """
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        candidates = [
            os.getenv("DATASET_ROOT", ""),
            os.path.join(repo_root, "Dataset Final", "Datasets"),
            os.path.join(os.path.dirname(repo_root), "Dataset Final", "Datasets"),
            r"E:\project final year\Dataset Final\Datasets",
        ]
        base_dir = next((p for p in candidates if p and os.path.exists(p)), candidates[-1])
        extracted_chunks = []

        # 1. NIST Cybersecurity Framework PDF
        nist_pdf = os.path.join(base_dir, 'Policies', 'NIST', 'NIST.CSWP.29.pdf')
        if os.path.exists(nist_pdf):
            try:
                doc = pymupdf.open(nist_pdf)
                for page_num in range(min(15, len(doc))):
                    text = doc[page_num].get_text().strip()
                    if len(text) > 100:
                        extracted_chunks.append({
                            "title": f"NIST Cybersecurity Framework (Page {page_num+1})",
                            "text": text[:800],
                            "source": "NIST.CSWP.29.pdf",
                            "category": "Policies",
                            "repository_type": "team"
                        })
            except Exception as e:
                logger.error(f"Error reading NIST PDF: {e}")

        # 2. Microsoft 2025 Annual Report DOCX
        msft_docx = os.path.join(base_dir, 'Annual_Reports', 'Microsoft', '2025_AnnualReport.docx')
        if os.path.exists(msft_docx):
            try:
                doc = docx.Document(msft_docx)
                paragraphs = [p.text.strip() for p in doc.paragraphs if len(p.text.strip()) > 80]
                for i in range(0, len(paragraphs), 3):
                    chunk_text = " ".join(paragraphs[i:i+3])
                    if chunk_text:
                        extracted_chunks.append({
                            "title": f"Microsoft 2025 Annual Report (Chunk {i//3 + 1})",
                            "text": chunk_text[:800],
                            "source": "2025_AnnualReport.docx",
                            "category": "Annual_Reports",
                            "repository_type": "team"
                        })
            except Exception as e:
                logger.error(f"Error reading Microsoft docx: {e}")

        # 3. IBM 2025 Annual Report PDF
        ibm_pdf = os.path.join(base_dir, 'Annual_Reports', 'IBM', 'ibm-annual-report-2025.pdf')
        if os.path.exists(ibm_pdf):
            try:
                doc = pymupdf.open(ibm_pdf)
                for page_num in range(min(12, len(doc))):
                    text = doc[page_num].get_text().strip()
                    if len(text) > 100:
                        extracted_chunks.append({
                            "title": f"IBM 2025 Annual Report (Page {page_num+1})",
                            "text": text[:800],
                            "source": "ibm-annual-report-2025.pdf",
                            "category": "Annual_Reports",
                            "repository_type": "team"
                        })
            except Exception as e:
                logger.error(f"Error reading IBM PDF: {e}")

        # 4. Intel 2025 Annual Report PDF
        intel_pdf = os.path.join(base_dir, 'Annual_Reports', 'Intel', 'Intel 2025 annual report final.pdf')
        if os.path.exists(intel_pdf):
            try:
                doc = pymupdf.open(intel_pdf)
                for page_num in range(min(10, len(doc))):
                    text = doc[page_num].get_text().strip()
                    if len(text) > 100:
                        extracted_chunks.append({
                            "title": f"Intel 2025 Annual Report (Page {page_num+1})",
                            "text": text[:800],
                            "source": "Intel 2025 annual report final.pdf",
                            "category": "Annual_Reports",
                            "repository_type": "team"
                        })
            except Exception as e:
                logger.error(f"Error reading Intel PDF: {e}")

        # 5. Enron Emails CSV
        enron_csv = os.path.join(base_dir, 'Emails', 'Enron_Email', 'emails.csv')
        if os.path.exists(enron_csv):
            try:
                with open(enron_csv, 'r', encoding='utf-8', errors='ignore') as f:
                    reader = csv.reader(f)
                    next(reader, None)  # header
                    count = 0
                    for row in reader:
                        if len(row) > 1 and len(row[1]) > 100:
                            extracted_chunks.append({
                                "title": f"Enron Executive Mail ({row[0][:30]})",
                                "text": row[1][:700].replace('\n', ' '),
                                "source": "emails.csv",
                                "category": "Emails",
                                "repository_type": "team"
                            })
                            count += 1
                            if count >= 15:
                                break
            except Exception as e:
                logger.error(f"Error reading Enron CSV: {e}")

        # 6. Fallback Seed if disk read returned 0
        if not extracted_chunks:
            extracted_chunks = [
                {
                    "title": "NIST Cybersecurity Framework Overview",
                    "text": "The NIST Cybersecurity Framework (CSF 2.0) outlines Identify, Protect, Detect, Respond, and Recover core functions for enterprise risk governance.",
                    "source": "NIST.CSWP.29.pdf",
                    "category": "Policies",
                    "repository_type": "team"
                },
                {
                    "title": "Microsoft 2025 Annual Financial Report",
                    "text": "Microsoft fiscal highlights reflect double-digit growth in Azure AI Services, Intelligent Cloud infrastructure, and enterprise productivity software.",
                    "source": "2025_AnnualReport.docx",
                    "category": "Annual_Reports",
                    "repository_type": "team"
                }
            ]

        texts = [c["text"] for c in extracted_chunks]
        embs = encode_in_bounded_batches(
            self.model,
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
        self.index.add(np.asarray(embs, dtype='float32'))
        for c in extracted_chunks:
            c.setdefault("active", True)
        self.documents.extend(extracted_chunks)

    def search_vector_store(self, query: str, user=None, top_k: int = 4) -> List[Dict[str, Any]]:
        """
        Executes vector similarity search over FAISS index with server-side security filters
        and active-chunk filtering (excluding deleted/superseded document versions).
        """
        if not self.is_initialized:
            self.initialize_embeddings()

        raw_q = encode_in_bounded_batches(
            self.model,
            [query],
            batch_size=1,
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
        k_search = min(max(top_k * 4, 20), max(1, self.index.ntotal))
        scores, indices = self.index.search(np.asarray(raw_q, dtype='float32'), k_search)

        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx < 0 or idx >= len(self.documents):
                continue

            doc = self.documents[idx]
            if not doc.get("active", True):
                continue

            # Grounding Threshold Enforcement (similarity >= 0.65)
            if float(score) < 0.65:
                continue
            repo_type = doc.get("repository_type", "team")
            uploaded_by = doc.get("uploaded_by")
            
            if repo_type == "personal":
                if not user or not user.is_authenticated:
                    continue
                if user.role != 'admin' and uploaded_by != user.username:
                    continue

            results.append({
                "title": doc.get("title", "Enterprise Document"),
                "text": doc.get("text", ""),
                "source": doc.get("source", "Dataset Final"),
                "category": doc.get("category", "General"),
                "score": float(score),
                "confidence": f"{round(float(score) * 100, 1)}%"
            })

            if len(results) >= top_k:
                break

        return results

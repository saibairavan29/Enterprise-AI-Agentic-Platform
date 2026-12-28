# Enterprise AI Decision Intelligence Platform (EDIP)

An offline-first **Enterprise AI Decision Intelligence Platform** that ingests, cleanses, and repositories heterogeneous enterprise data, evaluates data quality and conflicts using explainable Machine Learning, simulates workforce policy impacts, and provides an evidence-grounded Enterprise Knowledge Assistant powered by local LLM inference.

---

## 1. Project Overview

EDIP unifies enterprise data engineering, explainable machine learning, knowledge graph reasoning, and local retrieval-augmented generation (RAG) into a single on-premise platform without relying on external cloud LLM APIs. All inference, embeddings, vector indexing, and analytics execute locally while enforcing repository-level authorization and memory-safety guardrails.

---

## 2. Key Features

- **Offline-First Local AI:** Powered by local **Ollama (`phi3.5:latest`)**, **BAAI/bge-small-en-v1.5** (384-dim RAG embeddings), **all-MiniLM-L6-v2** (384-dim conflict/fallback embeddings), and **FAISS** (with automatic NumPy fallback when native `_swigfaiss.pyd` is blocked).
- **Multi-Format Document Ingestion:** SHA-256 duplicate detection, MIME signature validation, and parsers for `.pdf` (text + Tesseract OCR), `.docx`, `.xlsx`/`.xls`, `.csv`, `.json`, `.txt`, `.html`/`.mhtml`, and `.png`/`.jpg` OCR images.
- **Hybrid Knowledge Graph (Team + Personal):** Authorization-aware `NetworkX MultiDiGraph` separating the shared Team Repository graph from per-user isolated Personal Repository graphs.
- **Deterministic Structured Analytics & Indian Currency Standard:** Exact `COUNT`, `COUNT_DISTINCT`, `SUM`, `AVG`, `MIN`, `MAX` (with tied-record reporting), `GROUP BY`, conditional filtering, and Indian Rupee (`₹`) / lakh / crore numbering.
- **EDQI & EKCD:** Explainable data quality scoring (RandomForest, XGBoost, Isolation Forest, TreeSHAP) and batch-based incremental conflict detection.
- **AI Policy Impact Simulator:** Workforce attrition/impact simulation using RandomForest pipelines and TreeSHAP feature attributions.
- **RAM Watchdog Protection:** Background memory monitoring (`12.5 GB` workload threshold, `13.0 GB` hard stop) to prevent system OOM on 16 GB developer hardware.

---

## 3. System Architecture

```text
React 19 + Vite Frontend (localhost:5173)
        │  JWT Auth (Access + Rotated Refresh + Concurrent Mutex)
        ▼
Django 5 / DRF Backend (127.0.0.1:8000)
  ├── ingestion & repository   ──► PostgreSQL (Primary) / SQLite3 (Fallback)
  ├── edqi & policy_simulator  ──► Scikit-learn, XGBoost, Isolation Forest, TreeSHAP
  ├── ekcd & knowledge_conflict──► NetworkX Hybrid KG + MiniLM Batch Conflict Scan
  ├── knowledge_assistant      ──► Orchestrator → Structured Engine / FAISS + BGE RAG / KG
  │                                  └──► Ollama phi3.5:latest (127.0.0.1:11434)
  └── Celery Worker & Beat     ──► Redis / Memurai (Async Ingestion & Conflict Tasks)
```

---

## 4. Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 19, Vite 8, Axios, Bootstrap Icons |
| **Backend** | Python 3.12, Django 5, Django REST Framework, SimpleJWT |
| **Databases** | PostgreSQL (Primary), SQLite3 (Fallback) |
| **Local LLM** | Ollama (`phi3.5:latest` — Phi-3.5 Mini 3.8B Q4) |
| **Embeddings & Vector Search** | `BAAI/bge-small-en-v1.5`, `all-MiniLM-L6-v2`, FAISS (`IndexFlatIP`) + NumPy fallback |
| **ML & XAI** | Scikit-learn, XGBoost, Isolation Forest, SHAP (TreeSHAP) |
| **Knowledge Graph** | NetworkX (`MultiDiGraph`) |
| **Async & OCR** | Celery, Redis / Memurai, PyMuPDF, Tesseract OCR, `openpyxl`, `python-docx` |

---

## 5. Core Modules

| Module | Responsibility |
|---|---|
| `authentication` | Custom user registration, JWT login, profile management, and safe token refresh (`401` on deleted/invalid users). |
| `ingestion` | File upload validation, MIME/SHA-256 checks, multi-format parsers, Celery email/IMAP ingestion tasks. |
| `repository` | Canonical field resolution, Team vs Personal repository isolation, multi-version diffs, ERP schema mapping. |
| `edqi` | Weighted Data Quality Index (`A+`–`F`), RandomForest/XGBoost/IsolationForest predictions, bounded TreeSHAP explanations, remediation. |
| `ekcd` & `knowledge_conflict` | Hybrid Knowledge Graph service (`ekcd/graph_service.py`) and batch-based incremental conflict scanning (`ConflictScanRun`). |
| `knowledge_assistant` | Scope-first NLU orchestrator, deterministic analytics, Hybrid KG/RAG fusion, numerical/currency validation, 4-level console synthesis. |
| `policy_simulator` | Interactive workforce policy parameter simulation and TreeSHAP impact attributions. |
| `common` | RAM Watchdog (`ram_watchdog.py`), device utilities, and unified file extractor. |

---

## 6. Knowledge Assistant Architecture

1. **NLU & Query Planning (`orchestrator.py`):** Normalizes curated cue-word typos (`_normalize_nlu_cues`) without altering column names or IDs, detects dataset-scoped aggregations (`_is_dataset_scoped_aggregation_query`) to return `CLARIFICATION_REQUIRED` when multiple datasets exist and no file is selected, and extracts schema-aware `group_by` dimensions (including nested JSON arrays).
2. **Deterministic Structured Analytics (`structured_analytics.py`):** Computes exact `COUNT`, `COUNT_DISTINCT`, `SUM`, `AVG`, `MIN`, `MAX` (including tied record IDs), and grouped aggregations directly from parsed XLSX/CSV/JSON/PDF tables without LLM math.
3. **Hybrid RAG & KG Retrieval (`rag_service.py`, `ekcd/graph_service.py`):** Locks retrieval to the authorized document scope when selected, fuses FAISS/NumPy dense passages with bounded multi-hop Knowledge Graph paths, and maps claims to evidence (`claims_mapping`).
4. **Summary Quality & Grounding (`llm_client.py`):** Enforces a consistent four-section summary structure (`Overview`, `Key Findings`, `Important Numbers`, `Conclusion`), formats INR values with Indian grouping (`₹1,79,980.00`), validates numerical/currency/fiscal-year consistency, and falls back to compressed source-grounded summaries if local LLM validation fails.
5. **Grounded Response Console (`UniversalKnowledgeAssistant.jsx`):** Renders formatted Markdown (`renderFormattedText`) across both the chat thread and the `Answer` console tab alongside `Evidence & Sources` and `KG Path` tabs.

---

## 7. Hybrid Knowledge Graph

Implemented in `backend/ekcd/graph_service.py` using `NetworkX MultiDiGraph`:
- **Team Graph:** Shared graph built strictly from authorized active Team Repository documents.
- **Personal Graph:** Isolated per authenticated user ID with lazy initialization and bounded LRU caching; Personal entities never leak into the Team graph or other users' sessions.
- **Versioning & Provenance:** Tracks graph versions, invalidates stale caches on repository updates, and attaches document/record provenance to retrieved paths.

---

## 8. Enterprise Data Quality Intelligence (EDQI)

- Evaluates Completeness, Validity, Consistency, Uniqueness, and Timeliness metrics.
- Uses trained RandomForest, XGBoost, and Isolation Forest models (`trained_models/`) with bounded TreeSHAP explainers (`maxsize=4`) and LRU prediction caches (`max_entries=128`).
- Streams `.xlsx` (`read_only=True`) and `.csv` inputs and uses ORM `select_related()` projections on assessment history.

---

## 9. AI Policy Impact Simulator

- Reads policy parameters from `backend/config/policy_features.json` without eager ML deserialization on config fetch.
- Lazy-loads `WorkforcePolicyImpactSimulator` and bounded TreeSHAP baseline matrices (`_max_baseline_cache_entries=4`) when executing simulations.

---

## 10. Authentication and Authorization

- JWT access (`3600s`) and rotated refresh (`7d`) tokens via SimpleJWT (`ROTATE_REFRESH_TOKENS=True`).
- `CustomTokenRefreshView` catches `User.DoesNotExist` and returns structured HTTP `401` (`user_not_found`) instead of `500`.
- Frontend Axios interceptor (`frontend/src/api/client.js`) validates JWT format before refresh, skips refresh on `auth/login*` failures, and uses a shared `refreshPromise` mutex to coalesce concurrent `401` responses.
- Repository endpoints enforce strict Team vs Personal ownership isolation (`SECURITY_FAILSAFE` / `404` / `403`).

---

## 11. Offline AI and Local LLM Configuration

- **Local LLM:** Ollama serving `phi3.5:latest` on `http://127.0.0.1:11434`.
- **Embeddings:** `BAAI/bge-small-en-v1.5` and `all-MiniLM-L6-v2` loaded from the local Hugging Face cache (`HF_HOME` / `SENTENCE_TRANSFORMERS_HOME`).
- **Environment Configuration:** Copy `.env.example` to `.env` and configure PostgreSQL, `DJANGO_SECRET_KEY`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `DATASET_ROOT`, and optional IMAP settings. Never commit `.env`.

---

## 12. Hardware and Software Requirements

- **OS:** Windows 11 (verified) or Linux/macOS
- **CPU / RAM:** Multi-core CPU (tested on AMD Ryzen 7 7445HS), **16 GB RAM** recommended
- **GPU (Optional):** NVIDIA GPU with 6 GB+ VRAM for Ollama acceleration (tested on RTX 4050 Laptop GPU); SentenceTransformers run on CPU if CUDA DLLs are blocked by OS policy
- **Software:** Python `3.10+` (tested on `3.12`), Node.js `18+`, PostgreSQL `17` (or SQLite3 fallback), Redis / Memurai (for Celery), Ollama, Tesseract OCR (for image/scanned PDF OCR)

---

## 13. Installation and Setup

### 1. Clone and Configure Environment
```bash
git clone https://github.com/saibairavan29/Enterprise-AI-Agentic-Platform.git
cd Enterprise-AI-Agentic-Platform
cp .env.example .env
```

### 2. Backend Setup
```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
cd backend
python manage.py migrate
```

### 3. Frontend Setup
```bash
cd frontend
npm install
```

### 4. Local AI Model
```bash
ollama pull phi3.5:latest
```

---

## 14. Running the Application

1. **Ollama Server:** `ollama serve` (listens on `http://127.0.0.1:11434`)
2. **Backend (Django):**
   ```bash
   cd backend
   ..\.venv\Scripts\python.exe manage.py runserver --noreload
   ```
3. **Frontend (Vite):**
   ```bash
   cd frontend
   npm.cmd run dev
   ```
4. **Optional Celery Worker & Beat (Windows):**
   ```bash
   cd backend
   ..\.venv\Scripts\python.exe -m celery -A enterprise_platform worker -l info --pool=solo
   ..\.venv\Scripts\python.exe -m celery -A enterprise_platform beat -l info
   ```

Open `http://localhost:5173/` in your browser. See [Docs/Installation/HOW_TO_RUN.md](./Docs/Installation/HOW_TO_RUN.md) for Windows service checks and troubleshooting.

---

## 15. Testing and Validation

- **Django System Check:** `python manage.py check` → **0 issues**.
- **Deterministic Backend Suites (28 Dec 2026):**
  - `python manage.py test knowledge_assistant --exclude-tag=live_llm` → **116/116 passed** (`live_llm`-tagged tests excluded).
  - `python manage.py test common` → **9/9 passed**.
  - `python manage.py test authentication` → **6/6 passed**.
- **Full Deterministic Baseline (20 Dec 2026):** `python manage.py test --exclude-tag=live_llm` → **182/182 passed**.
- **Frontend Production Build:** `npm.cmd run build` → **Passed** (`614ms`).
- **Live API & Chrome CDP Verification:** Verified 5-format live Ollama summaries (`PDF`, `DOCX`, `TXT`, `PNG/OCR`, `JSON`), 10-turn structured analytics, cross-user isolation, deleted-user refresh `401`, concurrent refresh coalescing, and Console `Answer` tab Markdown rendering (`s43` Chrome checks).

---

## 16. Project Structure

```text
├── backend/
│   ├── authentication/        # JWT auth, profile, safe token refresh
│   ├── common/                # RAM watchdog, device utils, unified extractor
│   ├── config/                # Policy Simulator models & feature configs
│   ├── core/                  # Shared exception handler & health endpoints
│   ├── edqi/                  # Data quality scoring, ML models, SHAP explainability
│   ├── ekcd/                  # Hybrid Knowledge Graph (Team + Personal)
│   ├── enterprise_platform/   # Django settings, DB routing, Celery app, URLs
│   ├── ingestion/             # Multi-format parsers & IMAP/Celery ingestion
│   ├── knowledge_assistant/   # NLU orchestrator, analytics, RAG, LLM synthesis
│   ├── knowledge_conflict/    # Batch incremental conflict detection
│   ├── policy_simulator/      # Workforce policy impact simulator
│   ├── repository/            # Document/record models & Team/Personal isolation
│   └── manage.py
├── frontend/
│   ├── src/api/client.js      # Axios client with refreshPromise mutex
│   ├── src/context/           # AuthContext
│   └── src/pages/             # Dashboard, Repository, EDQI, EKCD, Assistant, Simulator
├── Docs/
│   ├── Architecture/        # System design, ER diagram, implementation & stream specs
│   ├── API/                 # API contract documentation
│   ├── Installation/        # Setup and run guides
│   └── Technical_Reports/   # Health checks, EDQI/dataset audits, memory reports
├── Testing/                   # Test fixtures
├── trained_models/            # Pre-trained EDQI joblib artifacts
├── .env.example               # Environment variable template
├── PROJECT_PROGRESS.md        # Chronological development & 10-day progress log
└── requirements.txt           # Python dependencies
```

---

## 17. Current Development Status

Core backend modules, PostgreSQL/SQLite dual-database support, Hybrid Knowledge Graph, deterministic analytics, authentication refresh stabilization, and the React/Vite UI are implemented and verified across deterministic automated suites and targeted live API/browser checks. Detailed chronological history is maintained in [PROJECT_PROGRESS.md](./PROJECT_PROGRESS.md).

---

## 18. Known Limitations

- **Pending Browser Checks:** Live Chrome verification of **Markdown table rendering** inside the Grounded Response Console `Answer` tab and **backend-unavailable UI error handling** remain unverified.
- **Excluded `live_llm` Unit Tests:** Automated `manage.py test` runs exclude `@tag('live_llm')` tests (`--exclude-tag=live_llm`); live Ollama inference is verified through live API checks instead.
- **CPU Embedding Fallback:** SentenceTransformers run on CPU (`torch==2.13.0+cpu`) on Windows systems where Application Control blocks `c10_cuda.dll`; Ollama uses GPU acceleration when available.
- **Native FAISS Fallback:** On Windows environments where `_swigfaiss.pyd` is blocked, vector retrieval falls back to `_NumpyFlatIPIndex`.
- **Curated NLU Typo Map:** `_NLU_TYPO_MAP` normalizes common cue-word typos without global edit-distance rewriting to protect column names and IDs.

---

## 19. Future Development

1. Complete the remaining Chrome browser edge checks (Markdown table rendering in Console `Answer` tab and backend-unavailable UI error handling).
2. Expand automated end-to-end UI regression coverage.
3. Add optional containerized deployment profiles for consistent cross-platform GPU/FAISS execution.

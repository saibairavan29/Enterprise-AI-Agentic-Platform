# COMPLETE PLATFORM HEALTH CHECK REPORT

**Project**: AI-Driven Intelligent Decision Support Framework for Enterprise Knowledge Management, Analytics, and Explainable Business Decisions  
**Audit Date**: 2026-12-15  
**Scope**: System-wide technical health check and functional validation (Phases 0–14) without modifying source code, datasets, or trained models.

---

## 1. Executive Summary

- **Overall Platform Health**: **PARTIAL / CRITICAL BOOT BLOCKER ON THIS HOST**
- **Modules Inspected**: 11 (Environment/Core, Authentication, Ingestion & Parsers, EDQI, Explainability/SHAP, EKCD/Knowledge Conflict, Universal Knowledge Graph, Knowledge Assistant/Hybrid RAG, Repository & Versioning, Policy Impact Simulator, Analytics/Dashboard & Frontend)
- **Passing**: 3 (`Authentication`, `Repository & Versioning`, `EKCD / Knowledge Conflict`)
- **Partially Passing**: 5 (`Ingestion & Parsers`, `EDQI`, `Explainability / SHAP`, `Universal Knowledge Graph`, `Analytics & Frontend`)
- **Failing**: 1 (`Policy Impact Simulator` — hardcoded missing `E:\` dataset path)
- **Blocked**: 2 (`Knowledge Assistant / Hybrid RAG` — OS Application Control blocks `_swigfaiss.pyd`, Ollama offline; `Gmail IMAP & Celery/Redis` — Redis not running, live mailbox not verified)
- **Critical Issues**:
  1. **OS Application Control blocks `faiss` (`_swigfaiss.pyd`)**, and `backend/knowledge_assistant/rag_service.py` imports `faiss` at module import time. Because `backend/enterprise_platform/urls.py` includes `knowledge_assistant.urls`, `manage.py check`, `manage.py runserver`, `manage.py test`, and all Django URL routing crash on startup with `ImportError`.
  2. **Hardcoded external `E:\` dataset paths** in `backend/policy_simulator/data_processor.py` and `backend/knowledge_assistant/rag_service.py` break Policy Simulation (18/23 test errors) and RAG disk indexing.
  3. **Cross-user data deletion on duplicate SHA-256 upload** in `backend/ingestion/services/upload_service.py` (`Document.objects.filter(file_hash=file_hash)` deletes another user's document without scoping by `uploaded_by`).
  4. **EDQI XAI post-ingestion crash** (`AttributeError: 'NoneType' object has no attribute 'algorithm'`) in `backend/edqi/explainability/explanation_service.py` when `TrainedModel` DB table is empty and `PredictionService` falls back to rule-based predictions.
- **Overall Readiness**: **Partially ready for demonstration** (once `_swigfaiss` Application Control block is resolved or `faiss` import is made lazy, and external dataset paths / DB model registration are configured). **Not yet ready for unmodified end-to-end demonstration or IEEE experimental validation** in its current host state.

---

## 2. Environment and Dependency Status

| Component | Status | Observed Details |
|---|---|---|
| Python | PASS | `Python 3.12.10` in both `.venv` and `backend/venv` |
| `requirements.txt` (21 pkgs) | PASS | `backend/check_dependencies.py`: 21 installed, 0 missing, 0 version mismatches |
| Node.js / npm | PASS (with caveat) | Node `v24.11.1`, `npm.cmd` `11.6.2` (`npm.ps1` blocked by PowerShell ExecutionPolicy) |
| Database (SQLite3) | PASS | `backend/db.sqlite3` active (`USE_POSTGRES` false); 35 tables; 0 pending migrations |
| PostgreSQL | NOT CONFIGURED | Not listening on port 5432; `USE_POSTGRES` defaults to `False` |
| Redis / Celery | BLOCKED | Redis not listening on `localhost:6379` (`Timeout connecting to server`); Celery Beat 30s schedule verified in `settings.py` |
| Ollama / Phi-3.5 Mini | BLOCKED | Not listening on `localhost:11434`; `ollama list` failed (`Unable to init instance: Unspecified error`) |
| Tesseract OCR | MISSING | `tesseract` not on PATH; `C:\Program Files\Tesseract-OCR\tesseract.exe` absent |
| FAISS (`faiss-cpu`) | FAIL / BLOCKED | `ImportError: DLL load failed while importing _swigfaiss: An Application Control policy has blocked this file` (both `.venv` and `backend/venv`, sandboxed and unsandboxed) |
| `python-magic` | MISSING | `No module named 'magic'` (MIME check uses custom magic-byte validator in `common/validators.py`) |
| NetworkX / XGBoost / SHAP / SentenceTransformers | PASS | `networkx 3.7`, `xgboost 3.4.1`, `shap 0.52.0`, `sentence_transformers 5.7.0`, `sklearn 1.8.0` |
| External Datasets (`E:\...`) | MISSING | `E:\project final year\Dataset Final\Datasets\...` not present on this host |

---

## 3. Module-Wise Results

*Note: Because `urls.py` crashes on `import faiss`, API and non-FAISS unit tests below were executed in an isolated scratch test harness that stubbed `faiss` in `sys.modules` solely to unblock URL resolution for unrelated apps. Unstubbed `manage.py check` fails.*

| Module / Test Case | Expected Result | Actual Result | Status | Evidence |
|---|---|---|---|---|
| **Phase 0**: `manage.py check` (unstubbed) | 0 issues | Crashes on `import faiss` (`_swigfaiss` blocked) | FAIL | `backend/knowledge_assistant/rag_service.py:7` |
| **Phase 0**: Frontend `oxlint` & `vite build` | 0 errors, build succeeds | `oxlint`: 0 errors, 42 warnings; `vite build`: 551ms | PASS | `frontend/package.json` |
| **Phase 1**: Manual upload validation (empty, `.exe`, fake PDF) | HTTP 400 validation errors | Empty -> 400, `.exe` -> 400, fake PDF -> 400 | PASS | E2E harness (`common/validators.py`) |
| **Phase 1**: Duplicate SHA-256 handling | Safe deduplication without cross-user data loss | Deletes existing `Document` across all users (`u1` doc deleted by `u2`) | FAIL | `backend/ingestion/services/upload_service.py:41-46` |
| **Phase 1**: Gmail IMAP live polling | Live inbox polling every 30s | 30.0s schedule verified in `settings.py`; Redis/Celery offline; live IMAP not tested | BLOCKED | `backend/enterprise_platform/settings.py:265-270` |
| **Phase 2**: Digital Parsers (PDF, Excel, JSON, CSV, TXT, DOCX, API) | Extract content/structured data | All 7 parsers returned `PARSED` | PASS | `backend/ingestion/parsers/` |
| **Phase 2**: Image / Scanned PDF OCR | Extract text via Tesseract | Fails (`Tesseract executable not found`) | BLOCKED | `Testing/TestFiles/employee_card.png` |
| **Phase 2**: Schema Mapping & Standardization | Map aliases & validate types | Mapped CSV (50% accuracy), validated numeric rules | PASS | `schema_service.py`, `standardization_service.py` |
| **Phase 3**: EDQI 5-dimension weights | `0.30, 0.25, 0.20, 0.15, 0.10` | Exact match for `tabular`; `KNOWN_DIMS` skips non-tabular dims | PARTIAL | `backend/edqi/calculators/quality_score.py:12-19,101` |
| **Phase 3**: EDQI ML models (`RF`, `XGB`, `ISO`) | Active DB models predict | `TrainedModel` DB count = 0 -> falls back to rules; `.joblib` v2.0.0 load with sklearn 1.7.1->1.8.0 warning | PARTIAL | `trained_models/*_v2.0.0_*`, `prediction_service.py` |
| **Phase 4**: SHAP TreeExplainer & Recommendations | Generate SHAP explanations | Standalone `SHAPTreeExplainer` works on `XGB_v2.0.0`; pipeline crashes when `model_obj is None` | PARTIAL | `backend/edqi/explainability/explanation_service.py:186` |
| **Phase 5**: EKCD (Knowledge Conflict) | Detect & review conflicts | 23/23 unit tests PASS; `/api/v1/conflicts/` & `/statistics/` return 200 | PASS | `backend/knowledge_conflict/` |
| **Phase 6**: UKG (NetworkX Graph) | Accurate entity/edge lookup | `initialize_graph()` builds 30 nodes, 8 edges; `search_graph` returns unrelated edges on missing entity | PARTIAL | `backend/ekcd/graph_service.py` |
| **Phase 7**: Knowledge Assistant (Hybrid RAG + Ollama) | FAISS + UKG + Phi-3.5 Mini | FAISS blocked by OS; Ollama offline; `rag_service.py:62` hardcoded `E:\` path; intent & reasoning engine work | BLOCKED | `backend/knowledge_assistant/` |
| **Phase 8**: Repository, Versioning & Auth | JWT auth, personal/team isolation | 4/4 auth tests, 8/8 repo tests PASS; E2E `u2` sees 0 `u1` personal docs | PASS | `backend/authentication/`, `backend/repository/` |
| **Phase 9**: Policy Impact Simulator | Baseline vs policy scenario + TreeSHAP | `PolicySimulatorSHAPService` loads pipeline, but `simulate_scenario` fails (`E:\...\IBM HR.csv` missing) | FAIL | `backend/policy_simulator/data_processor.py:11` |
| **Phase 10**: Analytics & Dashboard | Dashboard KPIs & monitoring | `backend/dashboard/views.py` is empty; UI uses `repository/dashboard-summary/` (200) | PARTIAL | `backend/dashboard/views.py`, `repository/views.py` |

---

## 4. API Validation Report

*(Executed with `faiss` stubbed in scratch harness; unstubbed server cannot start.)*

| Endpoint | Method | Test Result | HTTP Status | Notes |
|---|---|---|---|---|
| `/api/v1/health/` | GET | PASS | 200 | Returns `status: healthy`, `database_connection: healthy` |
| `/api/v1/auth/login/` | POST | PASS | 200 | Issues JWT access & refresh tokens |
| `/api/v1/repository/documents/` (no auth) | GET | PASS | 401 | Properly rejects unauthenticated request |
| `/api/v1/repository/documents/` (auth) | GET | PASS | 200 | Enforces personal/team isolation |
| `/api/v1/ingestion/upload/` | POST | PASS | 201 / 400 | 201 for valid CSV; 400 for empty, `.exe`, fake PDF |
| `/api/v1/ingestion/status/<id>/` | GET | PASS | 200 | Returns `COMPLETED` and 7 stage statuses |
| `/api/v1/repository/dashboard-summary/` | GET | PASS | 200 | Returns dashboard summary metrics |
| `/api/v1/repository/latest-status/` | GET | PASS | 200 | Returns polling status snapshot |
| `/api/v1/edqi/assess/` | POST | PASS | 200 | Returns quality score, grade, traceability, fallback ML status |
| `/api/v1/edqi/explainability/statistics/` | GET | PASS | 200 | Returns XAI statistics |
| `/api/v1/conflicts/statistics/` & `/api/v1/conflicts/` | GET | PASS | 200 | Returns conflict stats & list |
| `/api/v1/policy-simulator/config/` | GET | PASS | 200 | Returns approved policy variables |
| `/api/v1/knowledge-assistant/*` | POST/GET | BLOCKED | N/A | Blocked by OS `_swigfaiss` Application Control policy & offline Ollama |

---

## 5. Database Validation

- **Migration Status**: All migrations applied (`[X]`); `makemigrations --check --dry-run` reports `No changes detected`.
- **SQLite Tables**: 35 tables present in `backend/db.sqlite3`.
- **Data State**: Clean/empty operational tables (`Document: 0`, `KnowledgeDocument: 0`, `KnowledgeRecord: 0`, `TrainedModel: 0`, `KnowledgeConflict: 0`).
- **Transaction Issue**: `test_pipeline_transactional_rollback_on_failure` in `ingestion` failed (`AssertionError: 2 != 0` on `ProcessingHistory` count), indicating stage histories persisted despite rollback expectation.
- **Data Integrity Risk**: `DocumentUploadService.process()` purges `Document` records by `file_hash` globally across all users.

---

## 6. AI/ML Validation

- **EDQI (`RF_v2.0.0_20261004_080209`, `XGB_v2.0.0_20261004_080209`)**:
  - Artifacts load from `trained_models/` and predict + generate `SHAPTreeExplainer` values over the 10 leakage-free `EXPECTED_FEATURES`.
  - **Version Warning**: `scikit-learn` 1.7.1 -> 1.8.0 `InconsistentVersionWarning` and XGBoost pickle `UserWarning`.
  - **Operational Gap**: `TrainedModel` DB table has 0 rows, forcing `PredictionService` into `_execute_rule_fallback` at runtime.
  - **Leakage Check**: `EDQI_FEATURE_TARGET_LEAKAGE_AUDIT.md` documents v1.0.0 leakage and v2.0.0 leakage-free 10-feature redesign; legacy test `test_single_record_assessment` still asserts removed `'quality_score'` feature.
- **Policy Simulator (`random_forest_pipeline.joblib`)**:
  - `PolicySimulatorSHAPService` loads `model`, `column_transformer`, and `shap.TreeExplainer` (with sklearn 1.7.1 -> 1.8.0 warning), but runtime simulation fails due to missing `E:\...\IBM HR.csv`.
- **Knowledge Assistant Embeddings & LLM**:
  - `BAAI/bge-small-en-v1.5` fails offline without local HF cache (`httpx.ConnectError`).
  - `faiss.IndexFlatIP` blocked by Windows Application Control.
  - Ollama `phi3.5:latest` unavailable.

---

## 7. End-to-End Integration Results

| Workflow | Result | Summary |
|---|---|---|
| **A: Manual Document Ingestion** | PARTIAL | CSV upload -> 7-stage async `ThreadPoolExecutor` -> `COMPLETED` -> `Repository` -> auto `EDQI` (`86.7`). Image/OCR & FAISS indexing blocked. |
| **B: Gmail Ingestion** | BLOCKED / NOT VERIFIED | 30s Celery Beat schedule verified; Redis/Celery offline; live Gmail IMAP not verified. |
| **C: Data Quality & XAI** | PARTIAL | Rule-based scoring & `/api/v1/edqi/assess/` pass; post-ingestion XAI crashes when `TrainedModel` DB is empty. |
| **D: Knowledge Conflict** | PASS | 23/23 EKCD tests pass; conflict APIs return 200. |
| **E: Knowledge Assistant** | BLOCKED | Intent classifier & deterministic reasoning work; FAISS blocked by OS & Ollama offline. |
| **F: Policy Simulation** | FAIL | Config endpoint 200; `simulate_scenario` crashes on missing `E:\...\IBM HR.csv`. |
| **G: Access Control** | PARTIAL | Personal repository isolation & JWT auth pass; duplicate-hash upload deletes another user's `Document`. |

---

## 8. Performance Measurements

*(Measured in isolated SQLite test database on local Windows host, single-request samples, `faiss` stubbed in harness.)*

- `GET /api/v1/health/`: `9851.7ms` (cold first request including Django/ML imports)
- `POST /api/v1/ingestion/upload/` (120B CSV, async dispatch): `19.4ms`
- `GET /api/v1/repository/dashboard-summary/`: `15.0ms`
- `POST /api/v1/edqi/assess/` (120B CSV): `3.5ms`
- Frontend `vite build`: `551ms`

---

## 9. Security and Data Integrity Findings

1. **HIGH — Cross-User Document Deletion**: `DocumentUploadService.process()` (`backend/ingestion/services/upload_service.py:41-46`) deletes existing `Document` rows matching `file_hash` without filtering by `uploaded_by=user`.
2. **HIGH — Hardcoded Credentials Fallback**: `backend/enterprise_platform/settings.py:275-276` contains hardcoded fallback `EMAIL_USERNAME` and `EMAIL_APP_PASSWORD` string literals.
3. **MEDIUM — Permissive CORS with Credentials**: `backend/enterprise_platform/settings.py:175-176` sets `CORS_ALLOW_ALL_ORIGINS = True` alongside `CORS_ALLOW_CREDENTIALS = True`.
4. **PASS — Path Traversal**: `../../evil_test.txt` sanitized to `evil_test.txt`.
5. **PASS — Unauthenticated Access & SQLi**: Protected endpoints return `401`; `?search=' OR 1=1--` safely handled by ORM.

---

## 10. Error and Bug Register

| ID | Module | Issue | Severity | Source File | Recommended Fix |
|---|---|---|---|---|---|
| BUG-01 | Knowledge Assistant / Core | Eager `import faiss` crashes entire Django startup when `_swigfaiss.pyd` is blocked by Windows Application Control | CRITICAL | `backend/knowledge_assistant/rag_service.py:7` | Lazy-import `faiss` inside `SemanticRAGService` with graceful fallback/error, and unblock/sign `_swigfaiss.pyd` or use an alternative vector index |
| BUG-02 | Policy Simulator | Hardcoded `E:\project final year\Dataset Final\Datasets\HR\IBM_HR_Analytics\IBM HR.csv` causes `FileNotFoundError` | CRITICAL | `backend/policy_simulator/data_processor.py:11-12` | Make dataset path configurable via env/repo-relative path and bundle/reference a local dataset |
| BUG-03 | Knowledge Assistant | Hardcoded `E:\project final year\Dataset Final\Datasets` in `_load_datasets_from_disk` | HIGH | `backend/knowledge_assistant/rag_service.py:62` | Configure dataset root via env/settings and index `Repository` documents |
| BUG-04 | Ingestion | Duplicate `file_hash` purge deletes documents belonging to other users | HIGH | `backend/ingestion/services/upload_service.py:41-46` | Scope duplicate check to `uploaded_by=user` (or reject/version instead of deleting) |
| BUG-05 | EDQI / XAI | `explanation_service.py` accesses `model_obj.algorithm` when `model_obj` is `None` (rule fallback) | HIGH | `backend/edqi/explainability/explanation_service.py:186` | Guard `if model_obj is not None` and register active v2.0.0 `TrainedModel` rows in DB |
| BUG-06 | Security / Config | Hardcoded fallback `EMAIL_APP_PASSWORD` and `CORS_ALLOW_ALL_ORIGINS = True` with credentials | HIGH | `backend/enterprise_platform/settings.py:175-176,275-276` | Remove hardcoded email credentials and restrict `CORS_ALLOWED_ORIGINS` |
| BUG-07 | UKG | `search_graph` returns 3 unrelated fallback edges for non-existent entities | MEDIUM | `backend/ekcd/graph_service.py` | Return `[]` when no matching entity/path exists |
| BUG-08 | EDQI | `QualityScoreCalculator.KNOWN_DIMS` skips non-tabular dimensions (`ocr_confidence`, `readability`, etc.) | MEDIUM | `backend/edqi/calculators/quality_score.py:101-105` | Include category-specific dimension keys from `CATEGORY_WEIGHTS` |
| BUG-09 | Ingestion | `ProcessingHistory` rows persist on transactional rollback test (`2 != 0`) | MEDIUM | `backend/ingestion/orchestration/tests/test_orchestration.py:90` | Review transaction boundary vs `ProcessingHistory` persistence |
| BUG-10 | Ingestion / Schema | `test_schema_validation_raises_on_value_conflict` & `test_08_verify_repository_destination_paths` fail | MEDIUM | `backend/ingestion/schema/`, `backend/ingestion/tests_email_ingestion.py:325` | Fix conflict validation or update outdated test asset paths |
| BUG-11 | ML Artifacts | `sklearn` 1.7.1 -> 1.8.0 `InconsistentVersionWarning` on `.joblib` unpickling | LOW | `trained_models/`, `backend/config/random_forest_pipeline.joblib` | Align `scikit-learn` version or re-export models in 1.8.0 |
| BUG-12 | Frontend | `DataQualityExplainability.jsx` calls `explainability/cache/statistics` without trailing slash | LOW | `frontend/src/pages/DataQualityExplainability.jsx:100` | Add trailing slash `explainability/cache/statistics/` |

---

## 11. Final Module Status

- **Authentication**: `PASS`
- **Centralized Repository & Versioning**: `PASS`
- **EKCD (Knowledge Conflict Detection)**: `PASS`
- **Ingestion & Parsers**: `PARTIAL` (digital parsers pass; OCR blocked; cross-user duplicate-hash bug; 5 unit test failures)
- **EDQI**: `PARTIAL` (formula & v2.0.0 artifacts pass; 0 `TrainedModel` rows in DB; 2 outdated/failing tests)
- **Explainability (SHAP)**: `PARTIAL` (`SHAPTreeExplainer` works on models; crashes on `model_obj=None` fallback)
- **Universal Knowledge Graph (UKG)**: `PARTIAL` (graph builds cleanly; fallback returns unrelated edges on missing entities)
- **Analytics, Dashboard & Frontend**: `PARTIAL` (frontend builds/lints & repo summary APIs work; `dashboard/views.py` empty)
- **Policy Impact Simulator**: `FAIL` (hardcoded missing `E:\` dataset path)
- **Knowledge Assistant (Hybrid RAG + Ollama)**: `BLOCKED` (OS Application Control blocks `_swigfaiss.pyd`; Ollama offline)
- **Gmail IMAP & Celery/Redis**: `BLOCKED` (Redis not running; live IMAP not verified)

---

## 12. Prioritized Remediation Plan

1. **Critical Fixes**:
   - `backend/knowledge_assistant/rag_service.py` (`SemanticRAGService` / module top-level `import faiss`): Move `faiss` import inside `initialize_embeddings()` with safe error handling, and resolve the Windows Application Control block on `_swigfaiss.pyd` (or replace with pure-NumPy/HNSWlib fallback for blocked hosts).
   - `backend/policy_simulator/data_processor.py` (`PRIMARY_DATASET_PATH`): Replace hardcoded `E:\` path with an environment variable / project-relative dataset path.
2. **High-Priority Fixes**:
   - `backend/ingestion/services/upload_service.py` (`DocumentUploadService.process`): Filter `Document.objects.filter(file_hash=file_hash, uploaded_by=user)` so one user cannot delete another user's document.
   - `backend/edqi/explainability/explanation_service.py` (`get_explanation_for_prediction`): Handle `model_obj is None` safely, and register the v2.0.0 `TrainedModel` artifacts in `db.sqlite3`.
   - `backend/enterprise_platform/settings.py`: Remove hardcoded `EMAIL_APP_PASSWORD` fallback and set `CORS_ALLOW_ALL_ORIGINS = False`.
   - `backend/knowledge_assistant/rag_service.py` (`_load_datasets_from_disk`): Replace `E:\` path with configurable/repository-backed indexing.
3. **Medium-Priority Fixes**:
   - `backend/ekcd/graph_service.py` (`search_graph`): Return `[]` when no entity matches.
   - `backend/edqi/calculators/quality_score.py` (`KNOWN_DIMS`): Support all `CATEGORY_WEIGHTS` dimension keys.
   - Install Tesseract OCR, start Redis + Celery worker/beat, and start Ollama with `phi3.5:latest`.
4. **Low-Priority Improvements**:
   - `frontend/src/pages/DataQualityExplainability.jsx:100`: Add trailing slash to `explainability/cache/statistics/`.
   - Align `scikit-learn` version or re-serialize `.joblib` models under `1.8.0`.
   - Update outdated unit tests (`edqi/tests/test_assessment.py`, `ingestion/tests.py`, `ingestion/tests_email_ingestion.py`).

---

## 13. Final Readiness Assessment

- **Not ready for demonstration** (as-is on this host without resolving the `_swigfaiss` Application Control block, because Django fails to boot).
- **Partially ready for demonstration** (once `_swigfaiss` is unblocked or lazy-loaded and the `IBM HR.csv` path / Ollama / Redis services are started).
- **Functionally ready for demonstration**: **NO** (until Critical and High issues BUG-01 through BUG-06 are resolved).
- **Ready for research-paper experimental validation**: **NO** (Policy Simulator dataset path, Knowledge Assistant FAISS/Ollama, and EDQI DB model registration must be fixed and re-verified end-to-end first).

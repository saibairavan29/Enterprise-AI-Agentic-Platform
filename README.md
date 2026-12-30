# Enterprise AI Decision Intelligence Platform (EDIP)

An offline-first **Enterprise AI Decision Intelligence Platform** combining deterministic **Enterprise Data Quality Intelligence (EDQI)**, explainable Machine Learning (**Random Forest**, **XGBoost**, **Isolation Forest**, **SHAP TreeExplainer**), **Enterprise Knowledge Conflict Detection (EKCD)**, **Hybrid Knowledge Graph** reasoning, **Policy Impact Simulation**, and a local-LLM **Enterprise Knowledge Assistant** (`Ollama phi3.5:latest`).

For the full technical development history, dataset metrics, and verification log, see [PROJECT_PROGRESS.md](file:///c:/Final%20Year%20Project/Enterprise-AI-Agentic-Platform-main/PROJECT_PROGRESS.md) and [DATASET_INVENTORY.md](file:///c:/Final%20Year%20Project/Enterprise-AI-Agentic-Platform-main/backend/EDQI%20New%20Dataset/DATASET_INVENTORY.md).

---

## 1. Project Overview

EDIP unifies enterprise data engineering, explainable ML, and local RAG/KG analytics on-premise without external cloud LLM APIs. Every assessment pairs **authoritative deterministic quality scoring** with **supplementary ML predictions** and **visual SHAP attributions**, while enforcing Team vs. Personal repository isolation.

## 2. Key Capabilities

- **Authoritative Deterministic EDQI:** Weighted dimension scoring (`A+`–`F`), issue detection, repair impact projections, and mathematical score traceability.
- **Multi-Format Ingestion:** SHA-256 deduplication, MIME validation, and parsers for `CSV`, `XLSX`, `XLS`, `JSON`, `PDF`, `DOCX`, `TXT`, `PNG`, `JPG/JPEG`, `TIFF`, and `BMP`.
- **Explainable ML & Visual SHAP:** Phase 1 `AB_NYC_2019` classifiers (`Random Forest`, `XGBoost`), generic tabular `Isolation Forest` anomaly detection, and Universal Exploratory ML (`Task A` & `Task B`) with horizontal diverging SHAP bar charts.
- **Knowledge Assistant & Hybrid KG:** Deterministic structured analytics (`COUNT`, `SUM`, `AVG`, `MIN`, `MAX`, `GROUP BY`), Indian Rupee (`₹`) formatting, `NetworkX` Team/Personal graphs, `FAISS` + `BAAI/bge-small-en-v1.5` RAG, and local `Ollama phi3.5:latest`.
- **Policy Simulator & EKCD:** Workforce policy simulation and incremental batch conflict detection.
- **RAM Watchdog:** Background memory protection (`12.5 GB` workload threshold, `13.0 GB` hard stop).

## 3. Architecture Overview

```mermaid
flowchart LR
    UI["React 19 + Vite Frontend (5173)"] -->|JWT Auth| API["Django 5 + DRF Backend (8000)"]
    API --> PG["PostgreSQL / SQLite3"]
    API --> EDQI["Deterministic EDQI Engine"]
    API --> ML["Phase 1 ML + Universal Exploratory ML"]
    ML --> SHAP["SHAP TreeExplainer"]
    API --> KA["Knowledge Assistant + Hybrid KG + FAISS"]
    KA --> OLL["Ollama phi3.5:latest (11434)"]
```

## 4. Technology Stack

- **Frontend:** React 19, Vite 8, Bootstrap 5, Axios, Bootstrap Icons
- **Backend:** Python 3.12, Django 5, Django REST Framework, SimpleJWT
- **Database:** PostgreSQL (`enterprise_db`, primary) with SQLite3 fallback
- **ML / XAI:** `scikit-learn`, `xgboost`, `shap` (TreeExplainer), `joblib`, `pandas`, `numpy`
- **Local AI / Search:** Ollama (`phi3.5:latest`), `BAAI/bge-small-en-v1.5`, `all-MiniLM-L6-v2`, FAISS + NumPy fallback, `NetworkX`
- **Async & Parsing:** Celery, Redis / Memurai, `openpyxl`, `python-docx`, PyMuPDF, Tesseract OCR

## 5. EDQI Assessment Workflow

1. **Upload / Repository Selection:** User selects a local file or an authorized Team/Personal repository document in `DataQualityExplainability.jsx`.
2. **Deterministic Analysis:** Format-specific analyzers compute dimension scores, overall score, grade, and actionable findings.
3. **ML & SHAP Execution:** Applicable Phase 1 (`AB_NYC_2019` RF/XGB, tabular Isolation Forest) and Universal Exploratory (`Task A` / `Task B`) models execute with on-demand `TreeExplainer` SHAP attributions.
4. **Persistence & Visualization:** Results persist to `PredictionHistory`, `ExplainabilityReport`, `EnterpriseDataQualityReport`, and `QualityIssue`; the UI displays clean model cards and horizontal diverging SHAP charts.

## 6. Deterministic Scoring Methodology

- **Tabular Dimension Weights:** Completeness (`0.30`), Validity (`0.25`), Consistency (`0.20`), Uniqueness (`0.15`), Timeliness (`0.10`).
- **Formula:** $\text{Final Score} = \frac{\sum (\text{Dimension Score} \times \text{Weight})}{\sum \text{Active Dimension Weights}}$
- **Grades:** `A+` (`95–100`), `A` (`90–94.99`), `B` (`80–89.99`), `C` (`70–79.99`), `D` (`60–69.99`), `F` (`< 60`).

## 7. Supported File Formats

| Format | Deterministic EDQI | Universal Exploratory ML | SHAP |
|---|---|---|---|
| `CSV`, `XLSX`, `XLS` | Yes | Task A Random Forest | Yes |
| `JSON` | Yes | Task A Random Forest | Yes |
| `PDF`, `TXT` | Yes | Task B Random Forest + Decision Tree | Yes |
| `DOCX`, `PNG`, `JPG`, `TIFF`, `BMP` | Yes | Not Applicable | Not Applicable |

## 8. ML Model Inventory

- **Phase 1 Random Forest (`RF_v2.0.0_20261004_080209`):** `AB_NYC_2019` 10-feature supervised classifier (`HIGH_QUALITY`, `MEDIUM_QUALITY`, `POOR_QUALITY`).
- **Phase 1 XGBoost (`XGB_v2.0.0_20261004_080209`):** `AB_NYC_2019` 10-feature supervised classifier.
- **Phase 1 Isolation Forest (`ISO_v1.0.0_20260922_102725`):** Generic 10-feature tabular anomaly detector (`is_anomaly`, `anomaly_score`).

## 9. Universal Exploratory ML

Implemented in `backend/edqi/feature_engineering/universal/` using unified schema `v1.0.0`. Routes `CSV`/`XLSX`/`JSON` to **Task A** (`task_a_rf_v1.0.0`) and `PDF`/`TXT` to **Task B** (`task_b_rf_v1.0.0`, `task_b_dt_v1.0.0`). Explicitly marked **Exploratory — Not Production Approved**.

## 10. SHAP Explainability

Uses `shap.TreeExplainer` with reconstruction error verification (`<= 1e-4`), displayed as per-model horizontal diverging bar charts (`Features Supporting Prediction` vs. `Features Opposing Prediction` around a `0` reference line). SHAP values represent model contributions, not causal proof.

## 11. Dataset Overview

The `backend/EDQI New Dataset/` corpus contains `3,513` labeled/prepared samples (`1,153` clean baselines + `2,360` controlled corrupted variants) across `11` sources and `5` formats (`PDF`, `CSV`, `XLSX`, `JSON`, `TXT`). Full SHA-256 registry and splits are documented in [DATASET_INVENTORY.md](file:///c:/Final%20Year%20Project/Enterprise-AI-Agentic-Platform-main/backend/EDQI%20New%20Dataset/DATASET_INVENTORY.md) and [PROJECT_PROGRESS.md](file:///c:/Final%20Year%20Project/Enterprise-AI-Agentic-Platform-main/PROJECT_PROGRESS.md).

## 12. Example Assessment Results

| Dataset | Format | EDQI Score | Grade | Executed ML & SHAP |
|---|---|---:|---|---|
| `01_Employee_Master_250.xlsx` | XLSX | `98.8` | `A+` | Random Forest (`HIGH_QUALITY`, `70.4%`) + Isolation Forest + SHAP |
| `07_EHS_Safety_Report.pdf` | PDF | `97.0` | `A+` | Random Forest (`51.0%`) + Decision Tree (`50.2%`) + per-model SHAP |
| `README.txt` | TXT | `81.8` | `B` | Random Forest (`64.1%`) + Decision Tree (`83.2%`) + per-model SHAP |
| `10_OCR_Operations_Notice.png` | PNG | `93.9` | `A` | Deterministic EDQI only |

## 13. Repository Structure

```text
Enterprise-AI-Agentic-Platform-main/
├── backend/
│   ├── authentication/          # JWT auth, user profiles, safe token refresh
│   ├── common/                  # RAM watchdog, extractors, utilities
│   ├── edqi/                    # Deterministic EDQI, ML engine, universal features, SHAP, tests
│   ├── ekcd/ & knowledge_conflict/ # Hybrid KG + batch conflict detection
│   ├── ingestion/ & repository/ # Multi-format parsers, Team/Personal isolation
│   ├── knowledge_assistant/     # Orchestrator, structured analytics, RAG, local LLM
│   ├── policy_simulator/        # Workforce impact simulation + SHAP
│   └── EDQI New Dataset/        # Prepared corpus, manifests, and DATASET_INVENTORY.md
├── frontend/                    # React 19 + Vite 8 application
├── trained_models/              # Phase 1 RF, XGBoost, Isolation Forest artifacts
├── run_project.py               # Single-command Python launcher
├── PROJECT_PROGRESS.md          # Complete verified technical record
└── README.md                    # Project entry point
```

## 14. Installation Prerequisites

- Python `3.12+` (existing `.venv/` at repository root)
- Node.js `20+` / `24+` (`npm.cmd`)
- PostgreSQL (`5432`)
- Ollama (`11434`) with `phi3.5:latest` pulled
- Optional: Redis / Memurai (`6379`) for Celery tasks

## 15. Backend Setup

```powershell
.\.venv\Scripts\Activate.ps1
cd backend
..\.venv\Scripts\python.exe manage.py migrate
..\.venv\Scripts\python.exe manage.py check
```

## 16. Frontend Setup

```powershell
cd frontend
npm.cmd install
npm.cmd run build
```

## 17. Running the Application

Recommended single-command launcher from repository root:

```powershell
.\.venv\Scripts\python.exe run_project.py
```

Optional flags: `python run_project.py --no-celery` (skip Celery worker) or `python run_project.py --with-beat` (include Celery Beat). Press `Ctrl+C` once to stop launcher-managed processes.

## 18. Running Tests

```powershell
cd backend
..\.venv\Scripts\python.exe manage.py test edqi --verbosity=1 --noinput
..\.venv\Scripts\python.exe manage.py test knowledge_assistant --exclude-tag=live_llm --noinput
```

## 19. Current Limitations

- Universal exploratory models are **not production-approved** (`Task A` has `126` labeled samples; `Task B` uses synthetic truncation/line-drop labels rather than real OCR CER).
- Phase 1 `Random Forest` and `XGBoost` apply strictly to `AB_NYC_2019`-compatible schemas.
- `DOCX` and `PNG/JPG` have no exploratory ML models (deterministic EDQI only).
- SHAP values are associative model contributions, not causal proof.

## 20. Security and Offline-First Design

- Zero external LLM or monitoring APIs; all inference executes locally.
- JWT authentication with `401` handling for deleted/invalid users and concurrent refresh mutex in `frontend/src/api/client.js`.
- Personal repository documents, reports, exports, and recommendations are isolated per owner; Team repository assets are shared among authenticated users.

---

## Recent Development Update — 30 December 2026

- **EDQI Recommendation Resolution Persistence:** Added authenticated backend persistence (`POST /api/v1/edqi/explanations/<uuid:pk>/resolve-recommendation/`) in `ExplainabilityReport.processing_trace`, resolved Team Repository UUID lookup in `explainability_repository.py`, and clearly separated **Persisted Assessed Score** from **Projected Score After Fixes** without altering uploaded source data or deterministic EDQI scoring.
- **Enterprise Repository Previews & Card Layout:** Added JSON and DOCX file preview support in `backend/repository/views.py` and `Dashboard.jsx`, and fixed the Repository document inspector card so `Open Viewer` stays inside the card across all viewports.
- **Knowledge Assistant Repository Selector:** Replaced manual file-path entry in `UniversalKnowledgeAssistant.jsx` with an integrated Personal/Team Repository selector, filename search, and document dropdown using existing session file-context and RAG APIs.
- **Frontend Responsiveness Audit & Validation:** Refined `AppNavbar.jsx`, global CSS, tables, and mobile layouts; validated across desktop, zoom (`80%`–`500%`), and mobile (`320px`–`480px`, iPhone 16 `393 × 852`) via Edge CDP, with `vite build` (`0` errors), `oxlint` (`0` errors), and `114/114` EDQI backend tests passing.

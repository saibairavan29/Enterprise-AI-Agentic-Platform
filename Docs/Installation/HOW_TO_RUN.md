# How to Run the Enterprise AI Platform

This guide consolidates first-time setup, service startup, health checks, application URLs, and troubleshooting for the **Enterprise AI Decision Intelligence Platform (EDIP)** on Windows PowerShell.

---

## 1. Prerequisites & Services

- **Python:** `3.10+` (tested on `3.12.10`, virtual environment at `.\.venv`)
- **Node.js & npm:** `18+` (tested on `v24.11.1` / `11.6.2`)
- **PostgreSQL:** `postgresql-x64-17` Windows service on port `5432` (SQLite fallback at `backend/db.sqlite3` when `ALLOW_SQLITE_FALLBACK=True`)
- **Redis / Memurai:** `Memurai` Windows service on port `6379` (broker/backend for Celery)
- **Ollama:** Local API on port `11434` serving `phi3.5:latest`

Check or start the Windows services:

```powershell
Get-Service -Name "postgresql-x64-17", "Memurai" | Select-Object Name, Status
# If either is Stopped, run in an elevated PowerShell:
# Start-Service "postgresql-x64-17"
# Start-Service "Memurai"
```

---

## 2. First-Time Setup

From the repository root:

```powershell
# 1. Create/activate virtual environment and install dependencies
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Configure environment variables (edit .env with local credentials)
copy .env.example .env

# 3. Install frontend dependencies
cd frontend
npm.cmd install
cd ..

# 4. Apply Django migrations
cd backend
..\.venv\Scripts\python.exe manage.py migrate
cd ..

# 5. Verify Ollama model
ollama list
# If phi3.5:latest is missing:
# ollama pull phi3.5:latest
```

---

## 3. Recommended Startup: Single-Command Launcher (`run_project.py`)

Activate `.venv` (or invoke `.\.venv\Scripts\python.exe` directly) from the repository root:

```powershell
python run_project.py              # Default: Django + Vite + Ollama check/start + Celery Worker (if Memurai up)
python run_project.py --no-celery  # Skip both Celery Worker and Celery Beat
python run_project.py --with-beat  # Explicitly enable Celery Beat (optional; off by default)
```

- **Reused services:** Existing `postgresql-x64-17` (`5432`), `Memurai` (`6379`), and already-running `Ollama` (`11434`) are reused without starting duplicates.
- **Started processes:** Django (`manage.py runserver --noreload`), React/Vite (`npm.cmd run dev`), Celery Worker (`--pool=solo`, skipped if `--no-celery` or Memurai unavailable), `Ollama` (only if not already running), and Celery Beat (only with `--with-beat` when Memurai and `EMAIL_USERNAME`/`EMAIL_APP_PASSWORD` are configured).
- **URLs:** Frontend `http://localhost:5173`, Backend `http://127.0.0.1:8000`, Health `http://127.0.0.1:8000/api/v1/health/`.
- **Shutdown:** Press `Ctrl + C` once in the unified terminal to stop all launcher-managed child processes cleanly. Pre-existing Windows services and pre-existing Ollama remain running.

---

## 4. Manual Project Startup (Separate PowerShell Terminals)

### Terminal 1 — Ollama (Local LLM)
```powershell
& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" serve
```
*Listens on `http://127.0.0.1:11434`. Skip if Ollama is already running.*

### Terminal 2 — Django Backend
```powershell
cd backend; ..\.venv\Scripts\Activate.ps1; python manage.py runserver --noreload
```
*Runs at `http://127.0.0.1:8000/`. (`--noreload` prevents duplicate ML model processes in RAM.)*

### Terminal 3 — React / Vite Frontend
```powershell
cd frontend; npm.cmd run dev
```
*Runs at `http://localhost:5173/`.*

### Terminal 4 — Celery Worker (Optional, for Background/Email Ingestion & Conflict Tasks)
```powershell
cd backend; ..\.venv\Scripts\Activate.ps1; python -m celery -A enterprise_platform worker -l info --pool=solo
```
*(`--pool=solo` is required on Windows.)*

### Terminal 5 — Celery Beat (Optional, Scheduler)
```powershell
cd backend; ..\.venv\Scripts\Activate.ps1; python -m celery -A enterprise_platform beat -l info
```

---

## 4. Application URLs & Health Checks

- **Frontend UI:** `http://localhost:5173/`
- **Backend Base / Admin:** `http://127.0.0.1:8000/` | `http://127.0.0.1:8000/admin/`
- **Health Check:** `http://127.0.0.1:8000/api/v1/health/`
- **API Docs (Swagger / ReDoc):** `http://127.0.0.1:8000/api/v1/swagger/` | `http://127.0.0.1:8000/api/v1/redoc/`

Quick health verification in PowerShell:
```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/v1/health/" | ConvertTo-Json -Depth 4
Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" | Select-Object -ExpandProperty models | Select-Object name, size
Test-NetConnection -ComputerName 127.0.0.1 -Port 6379 | Select-Object TcpTestSucceeded
```

---

## 5. Shutdown & Troubleshooting

- **Stop Application Processes:** Press `Ctrl + C` in each open terminal (Vite, Celery Beat, Celery Worker, Django, Ollama). PostgreSQL and Memurai normally remain running as Windows services.
- **PowerShell blocks `npm`?** Use `npm.cmd` as shown above.
- **Port already in use (`8000`, `5173`, `11434`)?** Check owning process with `Get-NetTCPConnection -LocalPort <port> -State Listen` and close the duplicate terminal.
- **Database connection failure?** Verify `postgresql-x64-17` is `Running` and check `.env` against `.env.example` (if `ALLOW_SQLITE_FALLBACK=True`, Django falls back to `backend/db.sqlite3`).
- **PyTorch CPU fallback note:** Ollama uses the NVIDIA GPU when available, while Python `SentenceTransformers` fall back to CPU (`torch 2.13.0+cpu`) on Windows systems where Application Control blocks `c10_cuda.dll`.

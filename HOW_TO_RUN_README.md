# How to Run the Enterprise AI Platform (Simple Guide)

This guide gives you the exact Windows PowerShell commands to start the project.

---

## 1. Check Background Services (Quick Check)

PostgreSQL (database) and Memurai (Redis) run as Windows services. Check that both are **Running**:

```powershell
Get-Service -Name "postgresql-x64-17", "Memurai" | Select-Object Name, Status
```

If either one says `Stopped`, start it:

```powershell
Start-Service "postgresql-x64-17"
Start-Service "Memurai"
```

---

## 2. Start the App (3 Essential Terminals)

Open **3 separate PowerShell windows** and paste one command into each. Keep all 3 windows open while using the app.

### Terminal 1 — AI Model Server (Ollama)
```powershell
& "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" serve
```
*Runs local AI (`phi3.5:latest`) at `http://127.0.0.1:11434`.*

### Terminal 2 — Backend Server (Django)
```powershell
cd "C:\Final Year Project\Enterprise-AI-Agentic-Platform-main\backend"; ..\.venv\Scripts\Activate.ps1; python manage.py runserver --noreload
```
*Runs the API at `http://127.0.0.1:8000/`. (`--noreload` prevents duplicate processes from using extra RAM.)*

### Terminal 3 — Website Frontend (React / Vite)
```powershell
cd "C:\Final Year Project\Enterprise-AI-Agentic-Platform-main\frontend"; npm.cmd run dev
```
*Runs the website at `http://localhost:5173/`.*

---

## 3. Optional: Background Tasks & Gmail Ingestion (2 Extra Terminals)

Only open these if you want to run background jobs (like conflict scanning tasks or scheduled Gmail ingestion):

### Terminal 4 — Celery Worker
```powershell
cd "C:\Final Year Project\Enterprise-AI-Agentic-Platform-main\backend"; ..\.venv\Scripts\Activate.ps1; python -m celery -A enterprise_platform worker -l info --pool=solo
```
*(`--pool=solo` is required on Windows.)*

### Terminal 5 — Celery Beat (Scheduler)
```powershell
cd "C:\Final Year Project\Enterprise-AI-Agentic-Platform-main\backend"; ..\.venv\Scripts\Activate.ps1; python -m celery -A enterprise_platform beat -l info
```

---

## 4. Open the Application

Once the terminals say they are running, open your browser and go to:

**http://localhost:5173/**

---

## 5. How to Stop Everything

1. Click inside each open PowerShell window and press **`Ctrl + C`**.
2. PostgreSQL and Memurai stay running quietly as Windows services—you do not need to stop them.

---

## 6. Quick Troubleshooting

- **PowerShell blocks `npm`?** Always use `npm.cmd` (as shown above).
- **Port `8000` or `5173` already in use?** Make sure you don't have an old terminal still running the server. Close it with `Ctrl + C` and start again.
- **Ollama says address already in use?** Ollama is already running in the background—you can skip Terminal 1.
- **Want the full technical reference?** See [PROJECT_RUN_COMMANDS.txt](./PROJECT_RUN_COMMANDS.txt).

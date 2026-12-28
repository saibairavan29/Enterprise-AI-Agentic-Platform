"""
Single-command development launcher for the Enterprise AI Agentic Intelligence Platform (EDIP).

Usage:
    python run_project.py
    python run_project.py --no-celery
    python run_project.py --with-beat
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"
VENV_PYTHON = ROOT_DIR / ".venv" / "Scripts" / "python.exe"
ENV_FILE = ROOT_DIR / ".env"

DEFAULT_DB_HOST = "127.0.0.1"
DEFAULT_DB_PORT = 5432
DEFAULT_REDIS_HOST = "127.0.0.1"
DEFAULT_REDIS_PORT = 6379
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "phi3.5:latest"
DJANGO_PORT = 8000
VITE_PORT = 5173


def load_env_config(env_path: Path) -> dict[str, str]:
    """Read non-secret configuration values from .env without printing secret values."""
    cfg: dict[str, str] = {}
    if env_path.exists():
        for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            cfg[key] = val
    for k, v in os.environ.items():
        if k not in cfg:
            cfg[k] = v
    return cfg


def is_port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    """Return True if a TCP service is accepting connections on host:port."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def http_get_json(url: str, timeout: float = 3.0) -> tuple[int, dict | None]:
    """Perform a simple HTTP GET and optionally parse JSON."""
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(body)
            except json.JSONDecodeError:
                return resp.status, None
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except Exception:
        return 0, None


def http_status(url: str, timeout: float = 2.0) -> int:
    """Return HTTP status code for GET url, or 0 if unreachable."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception:
        return 0


def parse_host_port(url: str, default_host: str, default_port: int) -> tuple[str, int]:
    """Extract host and port from a URL string."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or default_host
    if host == "localhost":
        host = "127.0.0.1"
    port = parsed.port or default_port
    return host, port


def find_ollama_executable() -> str | None:
    """Locate the Ollama executable on Windows without installing anything."""
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        candidate = Path(local_app) / "Programs" / "Ollama" / "ollama.exe"
        if candidate.exists():
            return str(candidate)
    return shutil.which("ollama")


def _drain_stream(stream, prefix: str, ready_flag: dict | None = None, ready_token: str = "") -> None:
    """Read child process output asynchronously so pipes never block."""
    try:
        for raw_line in iter(stream.readline, ""):
            if not raw_line:
                break
            line = raw_line.rstrip()
            if ready_flag is not None and ready_token and ready_token in line:
                ready_flag["ready"] = True
            # Surface critical errors cleanly without flooding startup banner
            low = line.lower()
            if any(tok in low for tok in ("traceback", "error:", "critical", "fatal")):
                print(f"[{prefix}] {line}")
    except Exception:
        pass
    finally:
        try:
            stream.close()
        except Exception:
            pass


def spawn_managed_process(
    cmd: list[str],
    cwd: Path,
    name: str,
    ready_token: str = "",
) -> tuple[subprocess.Popen, dict]:
    """Launch a child process in its own Windows process group with non-blocking output."""
    creation_flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creation_flags,
    )
    ready_flag = {"ready": False}
    t = threading.Thread(
        target=_drain_stream,
        args=(proc.stdout, name, ready_flag, ready_token),
        daemon=True,
    )
    t.start()
    return proc, ready_flag


def terminate_process_tree(proc: subprocess.Popen, name: str) -> None:
    """Gracefully terminate a managed process and its Windows child tree."""
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
        else:
            proc.terminate()
            proc.wait(timeout=5)
        print(f"[STOPPED] {name} (PID {proc.pid})")
    except Exception as exc:
        print(f"[WARN] Could not stop {name} (PID {proc.pid}): {exc}")


class EdipLauncher:
    """Orchestrates pre-flight checks, ordered startup, health checks, and shutdown."""

    def __init__(self, no_celery: bool = False, with_beat: bool = False):
        self.no_celery = no_celery
        self.with_beat = with_beat and not no_celery
        self.managed: list[tuple[str, subprocess.Popen, bool]] = []  # (name, proc, critical)
        self.cfg: dict[str, str] = {}
        self.npm_cmd: str = ""
        self.memurai_ok: bool = False
        self.ollama_url: str = DEFAULT_OLLAMA_URL

    def shutdown_all(self) -> None:
        """Stop all processes started by this launcher in reverse startup order."""
        if not self.managed:
            return
        print("\nShutting down managed processes...")
        for name, proc, _ in reversed(self.managed):
            terminate_process_tree(proc, name)
        self.managed.clear()

    def validate_environment(self) -> bool:
        """Validate project directories, .venv Python, Node.js/npm.cmd, and .env presence."""
        if not BACKEND_DIR.exists() or not (BACKEND_DIR / "manage.py").exists():
            print("[ERROR] Django backend directory or manage.py not found.")
            return False
        if not FRONTEND_DIR.exists() or not (FRONTEND_DIR / "package.json").exists():
            print("[ERROR] React frontend directory or package.json not found.")
            return False
        if not VENV_PYTHON.exists():
            print(f"[ERROR] Virtual environment Python not found at {VENV_PYTHON}")
            return False

        node_exe = shutil.which("node")
        npm_cmd = shutil.which("npm.cmd") or shutil.which("npm")
        if not node_exe or not npm_cmd:
            print("[ERROR] Node.js or npm.cmd not found in PATH.")
            return False
        self.npm_cmd = npm_cmd

        self.cfg = load_env_config(ENV_FILE)
        if not ENV_FILE.exists():
            print("[WARN] .env file not found at project root; using environment defaults.")

        print("[OK] Python environment (.venv)")
        print("[OK] Node.js / npm.cmd")
        return True

    def check_postgres(self) -> bool:
        """Verify PostgreSQL connectivity or respect ALLOW_SQLITE_FALLBACK."""
        db_host = self.cfg.get("DB_HOST", DEFAULT_DB_HOST)
        if db_host == "localhost":
            db_host = "127.0.0.1"
        try:
            db_port = int(self.cfg.get("DB_PORT", str(DEFAULT_DB_PORT)))
        except ValueError:
            db_port = DEFAULT_DB_PORT

        allow_fallback = self.cfg.get("ALLOW_SQLITE_FALLBACK", "True").strip().lower() in ("1", "true", "yes")
        if is_port_open(db_host, db_port):
            print("[OK] PostgreSQL")
            return True
        if allow_fallback:
            print("[WARN] PostgreSQL unavailable; ALLOW_SQLITE_FALLBACK=True (SQLite fallback active)")
            return True
        print("[ERROR] PostgreSQL is unavailable and ALLOW_SQLITE_FALLBACK=False.")
        return False

    def check_memurai(self) -> None:
        """Verify Redis/Memurai connectivity without starting duplicate services."""
        broker_url = self.cfg.get("CELERY_BROKER_URL", f"redis://{DEFAULT_REDIS_HOST}:{DEFAULT_REDIS_PORT}/0")
        r_host, r_port = parse_host_port(broker_url, DEFAULT_REDIS_HOST, DEFAULT_REDIS_PORT)
        if is_port_open(r_host, r_port):
            self.memurai_ok = True
            print("[OK] Memurai")
        else:
            self.memurai_ok = False
            print("[WARN] Memurai unavailable; Celery services will be skipped")

    def check_or_start_ollama(self) -> bool:
        """Reuse running Ollama or start it, then verify the required Phi-3.5 Mini model."""
        self.ollama_url = self.cfg.get("OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL).rstrip("/")
        o_host, o_port = parse_host_port(self.ollama_url, "127.0.0.1", 11434)
        required_model = self.cfg.get("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL)

        code, tags_data = http_get_json(f"{self.ollama_url}/api/tags", timeout=3.0)
        if code == 200 and tags_data is not None:
            print("[OK] Ollama (already running)")
        elif is_port_open(o_host, o_port):
            print(f"[WARN] Port {o_port} is occupied and did not return valid Ollama /api/tags.")
            return True
        else:
            ollama_exe = find_ollama_executable()
            if not ollama_exe:
                print("[WARN] Ollama executable not found; local LLM queries will be unavailable.")
                return True
            proc, _ = spawn_managed_process([ollama_exe, "serve"], ROOT_DIR, "Ollama")
            self.managed.append(("Ollama", proc, False))
            deadline = time.time() + 35.0
            tags_data = None
            while time.time() < deadline:
                if proc.poll() is not None:
                    print("[WARN] Ollama process exited unexpectedly during startup.")
                    return True
                c, d = http_get_json(f"{self.ollama_url}/api/tags", timeout=2.0)
                if c == 200 and d is not None:
                    tags_data = d
                    break
                time.sleep(1.0)
            if tags_data is None:
                print("[WARN] Ollama did not become ready within 35s.")
                return True
            print("[STARTED] Ollama")

        models = [m.get("name", "") for m in (tags_data or {}).get("models", []) if isinstance(m, dict)]
        if any(required_model == m or m.startswith(required_model.split(":")[0] + ":") and required_model in m for m in models):
            print(f"[OK] Phi-3.5 Mini ({required_model})")
        else:
            print(f"[WARN] Required model '{required_model}' not found in Ollama (run 'ollama pull {required_model}').")
        return True

    def start_django(self) -> bool:
        """Start Django backend with --noreload and verify /api/v1/health/."""
        if is_port_open("127.0.0.1", DJANGO_PORT):
            print(f"[ERROR] Port {DJANGO_PORT} is already in use. Stop the existing backend first.")
            return False

        proc, _ = spawn_managed_process(
            [str(VENV_PYTHON), "manage.py", "runserver", "--noreload"],
            BACKEND_DIR,
            "Django",
        )
        self.managed.append(("Django Backend", proc, True))

        health_url = f"http://127.0.0.1:{DJANGO_PORT}/api/v1/health/"
        deadline = time.time() + 45.0
        while time.time() < deadline:
            if proc.poll() is not None:
                print("[ERROR] Django Backend exited prematurely during startup.")
                return False
            if http_status(health_url, timeout=2.0) == 200:
                print("[STARTED] Django Backend")
                return True
            time.sleep(0.75)

        print("[ERROR] Django Backend failed health check at /api/v1/health/.")
        return False

    def start_celery_worker(self) -> None:
        """Start Celery Worker (--pool=solo) if enabled and Memurai is available."""
        if self.no_celery:
            print("[SKIPPED] Celery Worker (--no-celery)")
            return
        if not self.memurai_ok:
            print("[SKIPPED] Celery Worker (Memurai unavailable)")
            return

        proc, ready_flag = spawn_managed_process(
            [str(VENV_PYTHON), "-m", "celery", "-A", "enterprise_platform", "worker", "-l", "info", "--pool=solo"],
            BACKEND_DIR,
            "CeleryWorker",
            ready_token="ready.",
        )
        self.managed.append(("Celery Worker", proc, False))

        deadline = time.time() + 20.0
        while time.time() < deadline:
            if proc.poll() is not None:
                print("[WARN] Celery Worker exited prematurely.")
                return
            if ready_flag["ready"]:
                print("[STARTED] Celery Worker")
                return
            time.sleep(0.5)
        if proc.poll() is None:
            print("[STARTED] Celery Worker")

    def start_celery_beat(self) -> None:
        """Start Celery Beat only when --with-beat is explicitly requested and configured."""
        if not self.with_beat:
            return
        if not self.memurai_ok:
            print("[SKIPPED] Celery Beat (Memurai unavailable)")
            return
        if not (self.cfg.get("EMAIL_USERNAME", "").strip() and self.cfg.get("EMAIL_APP_PASSWORD", "").strip()):
            print("[WARN] EMAIL_USERNAME or EMAIL_APP_PASSWORD missing; skipping Celery Beat.")
            return

        proc, ready_flag = spawn_managed_process(
            [str(VENV_PYTHON), "-m", "celery", "-A", "enterprise_platform", "beat", "-l", "info"],
            BACKEND_DIR,
            "CeleryBeat",
            ready_token="beat: Starting...",
        )
        self.managed.append(("Celery Beat", proc, False))

        deadline = time.time() + 15.0
        while time.time() < deadline:
            if proc.poll() is not None:
                print("[WARN] Celery Beat exited prematurely.")
                return
            if ready_flag["ready"]:
                print("[STARTED] Celery Beat")
                return
            time.sleep(0.5)
        if proc.poll() is None:
            print("[STARTED] Celery Beat")

    def start_frontend(self) -> bool:
        """Start React/Vite dev server and verify http://localhost:5173/."""
        if is_port_open("127.0.0.1", VITE_PORT):
            print(f"[ERROR] Port {VITE_PORT} is already in use. Stop the existing frontend first.")
            return False

        proc, _ = spawn_managed_process(
            [self.npm_cmd, "run", "dev"],
            FRONTEND_DIR,
            "Vite",
        )
        self.managed.append(("React Frontend", proc, True))

        fe_url = f"http://localhost:{VITE_PORT}/"
        deadline = time.time() + 30.0
        while time.time() < deadline:
            if proc.poll() is not None:
                print("[ERROR] React Frontend exited prematurely during startup.")
                return False
            if http_status(fe_url, timeout=2.0) == 200:
                print("[STARTED] React Frontend")
                return True
            time.sleep(0.5)

        print("[ERROR] React Frontend failed availability check at http://localhost:5173/.")
        return False

    def run(self) -> int:
        print("=" * 40)
        print(" ENTERPRISE AI PLATFORM — EDIP")
        print("=" * 40)
        print()

        if not self.validate_environment():
            return 1
        if not self.check_postgres():
            return 1
        self.check_memurai()
        self.check_or_start_ollama()

        if not self.start_django():
            self.shutdown_all()
            return 1

        self.start_celery_worker()
        self.start_celery_beat()

        if not self.start_frontend():
            self.shutdown_all()
            return 1

        print()
        print(f"Frontend: http://localhost:{VITE_PORT}")
        print(f"Backend:  http://127.0.0.1:{DJANGO_PORT}")
        print(f"Health:   http://127.0.0.1:{DJANGO_PORT}/api/v1/health/")
        print()
        print("Press CTRL+C to stop managed processes.")

        try:
            while True:
                for name, proc, critical in list(self.managed):
                    rc = proc.poll()
                    if rc is not None:
                        print(f"[ERROR] Managed process '{name}' exited with code {rc}.")
                        if critical:
                            self.shutdown_all()
                            return 1
                        self.managed = [item for item in self.managed if item[0] != name]
                time.sleep(1.0)
        except KeyboardInterrupt:
            self.shutdown_all()
            return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Start the Enterprise AI Agentic Intelligence Platform (EDIP).")
    parser.add_argument("--no-celery", action="store_true", help="Skip starting Celery Worker and Celery Beat.")
    parser.add_argument("--with-beat", action="store_true", help="Explicitly enable Celery Beat (requires Memurai and email config).")
    return parser.parse_args(argv)


def main() -> int:
    args = parse_args()
    launcher = EdipLauncher(no_celery=args.no_celery, with_beat=args.with_beat)

    def _handle_sig(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGINT, _handle_sig)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _handle_sig)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_sig)

    return launcher.run()


if __name__ == "__main__":
    sys.exit(main())

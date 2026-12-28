import os
import sys
import logging
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger('enterprise')


def _parse_bool(val: str, default: bool = False) -> bool:
    if val is None or val == '':
        return default
    return str(val).strip().lower() in ('true', '1', 'yes', 'on')


def _resolve_sqlite_path(base_dir: Path) -> Path:
    raw_path = os.getenv('SQLITE_DB_PATH', '').strip()
    if not raw_path:
        return base_dir / 'db.sqlite3'
    p = Path(raw_path)
    if p.is_absolute():
        return p
    repo_root = base_dir.parent
    candidate_repo = repo_root / p
    if candidate_repo.exists() or str(raw_path).startswith(('backend/', 'backend\\')):
        return candidate_repo
    return base_dir / p


def _sqlite_config(sqlite_path: Path) -> dict:
    return {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': sqlite_path,
        'OPTIONS': {
            'timeout': 60,
        },
    }


def build_initial_database_config(base_dir: Path) -> tuple[dict, dict]:
    """
    Builds initial Django DATABASES configuration without opening network connections
    at settings-module import time. PostgreSQL is the primary configured engine.
    """
    raw_engine = os.getenv('DB_ENGINE', 'postgresql').strip().lower()
    use_postgres_env = os.getenv('USE_POSTGRES', '').strip().lower()
    allow_fallback = _parse_bool(os.getenv('ALLOW_SQLITE_FALLBACK', 'True'), default=True)
    sqlite_path = _resolve_sqlite_path(base_dir)

    # Respect explicit sqlite3 configuration if requested
    explicit_sqlite = (
        raw_engine in ('sqlite', 'sqlite3', 'django.db.backends.sqlite3')
        and use_postgres_env not in ('true', '1', 'yes')
    )

    if explicit_sqlite:
        databases = {'default': _sqlite_config(sqlite_path)}
        state = {
            'PRIMARY_DB_ENGINE': 'sqlite3',
            'ALLOW_SQLITE_FALLBACK': allow_fallback,
            'SQLITE_DB_PATH': str(sqlite_path),
            'DB_FALLBACK_ACTIVE': False,
            'DB_DIAGNOSTIC_ERROR': None,
            'DB_INITIALIZED': False,
        }
        return databases, state

    pg_config = {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': os.getenv('DB_NAME', 'enterprise_db'),
        'USER': os.getenv('DB_USER', 'postgres'),
        'PASSWORD': os.getenv('DB_PASSWORD', 'postgres'),
        'HOST': os.getenv('DB_HOST', 'localhost'),
        'PORT': os.getenv('DB_PORT', '5432'),
        'CONN_MAX_AGE': 60,
    }
    databases = {'default': pg_config}
    state = {
        'PRIMARY_DB_ENGINE': 'postgresql',
        'ALLOW_SQLITE_FALLBACK': allow_fallback,
        'SQLITE_DB_PATH': str(sqlite_path),
        'DB_FALLBACK_ACTIVE': False,
        'DB_DIAGNOSTIC_ERROR': None,
        'DB_INITIALIZED': False,
    }
    return databases, state


def verify_or_fallback_database_at_startup(force: bool = False):
    """
    Verifies PostgreSQL connectivity once during application startup.
    - Scenario A: PostgreSQL reachable -> keep PostgreSQL active.
    - Scenario B: PostgreSQL unreachable & ALLOW_SQLITE_FALLBACK=True -> switch to existing SQLite once.
    - Scenario C: PostgreSQL unreachable & ALLOW_SQLITE_FALLBACK=False -> raise ImproperlyConfigured.
    """
    from django.conf import settings
    from django.db import connections

    if getattr(settings, 'DB_INITIALIZED', False) and not force:
        return

    # Avoid unnecessary connection attempts during schema/static-asset commands
    if not force and any(cmd in sys.argv for cmd in ('makemigrations', 'collectstatic')):
        return

    default_cfg = settings.DATABASES.get('default', {})
    if default_cfg.get('ENGINE') != 'django.db.backends.postgresql':
        settings.DB_INITIALIZED = True
        return

    try:
        import psycopg2
        conn = psycopg2.connect(
            dbname=default_cfg.get('NAME', 'enterprise_db'),
            user=default_cfg.get('USER', 'postgres'),
            password=default_cfg.get('PASSWORD', ''),
            host=default_cfg.get('HOST', 'localhost'),
            port=default_cfg.get('PORT', '5432'),
            connect_timeout=2,
        )
        conn.close()
        settings.DB_FALLBACK_ACTIVE = False
        settings.DB_DIAGNOSTIC_ERROR = None
        settings.DB_INITIALIZED = True
        logger.info(
            f"Primary PostgreSQL database connected ({default_cfg.get('HOST')}:{default_cfg.get('PORT')}/{default_cfg.get('NAME')})."
        )
        return
    except Exception as exc:
        # Sanitize diagnostic message without exposing credentials
        safe_err = f"{type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else 'Connection failed'}"
        logger.error(
            f"PostgreSQL connection failed for {default_cfg.get('HOST')}:{default_cfg.get('PORT')}/{default_cfg.get('NAME')}: {safe_err}"
        )

        if not getattr(settings, 'ALLOW_SQLITE_FALLBACK', True):
            raise ImproperlyConfigured(
                f"PostgreSQL is unavailable and ALLOW_SQLITE_FALLBACK is disabled. Diagnostic: {safe_err}"
            )

        sqlite_path = Path(getattr(settings, 'SQLITE_DB_PATH', Path(settings.BASE_DIR) / 'db.sqlite3'))
        is_test_run = 'test' in sys.argv
        if not is_test_run and not sqlite_path.exists():
            raise ImproperlyConfigured(
                f"PostgreSQL is unavailable ({safe_err}) and expected SQLite fallback database does not exist at {sqlite_path}."
            )

        sqlite_cfg = _sqlite_config(sqlite_path)
        configured = connections.configure_settings({'default': sqlite_cfg})['default']
        connections.close_all()
        settings.DATABASES['default'] = configured
        connections.databases['default'] = configured
        # Force Django ConnectionHandler to re-instantiate the SQLite DatabaseWrapper
        # (including sqlite3 DatabaseCreation) instead of reusing the PostgreSQL wrapper.
        try:
            del connections['default']
        except Exception:
            pass
        settings.DB_FALLBACK_ACTIVE = True
        settings.DB_DIAGNOSTIC_ERROR = safe_err
        settings.DB_INITIALIZED = True
        logger.warning(f"SQLite fallback activated at {sqlite_path} (PostgreSQL unavailable: {safe_err}).")

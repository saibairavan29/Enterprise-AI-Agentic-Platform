import logging
from pathlib import Path
from django.utils import timezone
from django.conf import settings
from django.db import connections
from django.db.utils import OperationalError
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions

logger = logging.getLogger('enterprise')


class HealthCheckView(APIView):
    """
    Health check API endpoint verifying service status, active database engine,
    connection health, and SQLite fallback state without exposing credentials.
    """
    permission_classes = [permissions.AllowAny]

    def get(self, request):
        db_status = "healthy"
        runtime_error = None
        conn = connections['default']
        raw_engine = conn.settings_dict.get('ENGINE', '')
        engine_label = 'postgresql' if 'postgresql' in raw_engine else ('sqlite3' if 'sqlite' in raw_engine else raw_engine)
        raw_name = str(conn.settings_dict.get('NAME', ''))
        safe_db_name = Path(raw_name).name if engine_label == 'sqlite3' and raw_name != ':memory:' else raw_name

        try:
            with conn.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        except Exception as e:
            runtime_error = f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else 'Connection failed'}"
            logger.error(f"Health check failed database connectivity verification: {runtime_error}")
            db_status = "unhealthy"

        fallback_active = bool(getattr(settings, 'DB_FALLBACK_ACTIVE', False))
        diagnostic_error = runtime_error or getattr(settings, 'DB_DIAGNOSTIC_ERROR', None)

        status_code = status.HTTP_200_OK if db_status == "healthy" else status.HTTP_503_SERVICE_UNAVAILABLE
        overall_status = "healthy" if db_status == "healthy" else "degraded"

        response_payload = {
            "success": db_status == "healthy",
            "status_code": status_code,
            "message": (
                "System status check completed successfully."
                if db_status == "healthy"
                else "Database connection failed."
            ),
            "data": {
                "application": "Enterprise AI Decision Intelligence Platform",
                "status": overall_status,
                "version": "1.0.0",
                "database_connection": db_status,
                "database": {
                    "engine": engine_label,
                    "name": safe_db_name,
                    "status": db_status,
                    "fallback_active": fallback_active,
                    "diagnostic_error": diagnostic_error,
                },
                "environment": "development" if settings.DEBUG else "production",
            },
            "errors": [diagnostic_error] if db_status != "healthy" and diagnostic_error else [],
            "timestamp": timezone.now().isoformat(),
        }

        return Response(response_payload, status=status_code)

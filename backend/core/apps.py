from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        from enterprise_platform.db_config import verify_or_fallback_database_at_startup
        verify_or_fallback_database_at_startup()

import logging
from celery import shared_task

logger = logging.getLogger('enterprise')


@shared_task(name='knowledge_conflict.tasks.run_conflict_scan_task')
def run_conflict_scan_task(batch_size: int = 500, force_rescan: bool = False):
    """
    Celery background task executing bounded incremental conflict detection.
    Lazy-imports ML/detection services inside task execution so Celery Beat stays lightweight.
    """
    from .services.scan_service import IncrementalConflictScanService
    logger.info("Celery Worker: Starting incremental conflict scan task...")
    service = IncrementalConflictScanService()
    return service.execute_incremental_scan(batch_size=batch_size, force_rescan=force_rescan)

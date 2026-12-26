from celery import Celery

from app.config import get_settings

settings = get_settings()
celery_app = Celery("docint", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(task_acks_late=True, worker_prefetch_multiplier=1, task_track_started=True)


@celery_app.task(name="docint.ingest_smoke")
def ingest_smoke(path: str) -> dict:
    """Day-1 smoke task: run ingestion and return stats. Persistence arrives with the Day-3 API."""
    from app.ingestion import IngestionError, ingest_file

    try:
        res = ingest_file(path)
        return {"ok": True, "kind": res.kind, "stats": res.stats, "warnings": res.warnings}
    except IngestionError as e:
        return {"ok": False, "error_code": e.code, "error": e.message}

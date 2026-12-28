# Ingestion Services Package (PEP 562 lazy exports to avoid eager parser imports)
__all__ = ["DocumentUploadService", "IngestionRoutingService"]


def __getattr__(name):
    if name == "DocumentUploadService":
        from .upload_service import DocumentUploadService
        return DocumentUploadService
    if name == "IngestionRoutingService":
        from .routing_service import IngestionRoutingService
        return IngestionRoutingService
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

class IngestError(Exception):
    """Job-level failure with a message stored on ingest_jobs.error."""

    def __init__(self, message: str, *, code: str = "INGEST_FAILED"):
        super().__init__(message)
        self.code = code

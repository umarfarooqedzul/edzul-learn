from __future__ import annotations

import uuid

from app.config import settings


def start_ingest_job(job_id: uuid.UUID) -> None:
    mode = (settings.ingest_execute or "cloud_run").lower()
    if mode == "local":
        from app.ingest.runner import run_job

        # Worker writes the terminal status. Do not raise — the row is the source of truth.
        run_job(job_id)
        return
    _run_cloud_job(job_id)


def _run_cloud_job(job_id: uuid.UUID) -> None:
    import google.auth
    import httpx
    from google.auth.transport.requests import Request

    project = settings.google_cloud_project_id
    region = settings.ingest_job_region
    name = settings.ingest_job_name
    if not project:
        raise RuntimeError("GOOGLE_CLOUD_PROJECT_ID is required to start the ingest job.")
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    creds.refresh(Request())
    url = (
        f"https://run.googleapis.com/v2/projects/{project}/locations/{region}"
        f"/jobs/{name}:run"
    )
    body = {
        "overrides": {
            "containerOverrides": [
                {
                    "args": ["-m", "jobs.ingest_job", "--job-id", str(job_id)],
                }
            ]
        }
    }
    response = httpx.post(
        url,
        json=body,
        headers={"Authorization": f"Bearer {creds.token}"},
        timeout=30.0,
    )
    if response.status_code >= 400:
        raise RuntimeError(f"jobs.run failed: {response.status_code} {response.text[:500]}")

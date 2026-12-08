"""Cloud Run Job entry: extract, split, embed a queued ingest_jobs row."""

from __future__ import annotations

import argparse
import uuid


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jobs.ingest_job")
    parser.add_argument("--job-id", required=True)
    args = parser.parse_args(argv)
    from app.ingest.runner import run_job

    return run_job(uuid.UUID(args.job_id))


if __name__ == "__main__":
    raise SystemExit(main())

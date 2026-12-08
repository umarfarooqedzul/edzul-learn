import pytest

from jobs.ingest_job import main


def test_ingest_job_requires_id():
    with pytest.raises(SystemExit):
        main([])

"""Apply Alembic migrations. Used by the staging Cloud Run Job."""

from __future__ import annotations

from alembic import command
from alembic.config import Config


def main() -> int:
    command.upgrade(Config("alembic.ini"), "head")
    print("alembic upgrade head: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""book source files for multi-PDF ingest

Revision ID: 20260921_0003
Revises: 20260919_0002
Create Date: 2026-09-21
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20260921_0003"
down_revision: Union[str, Sequence[str], None] = "20260919_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE books ADD COLUMN IF NOT EXISTS source_files JSONB")


def downgrade() -> None:
    op.execute("ALTER TABLE books DROP COLUMN IF EXISTS source_files")

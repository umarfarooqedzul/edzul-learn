"""figures extracted from textbook pages

Revision ID: 20260923_0004
Revises: 20260921_0003
Create Date: 2026-09-23
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20260923_0004"
down_revision: Union[str, Sequence[str], None] = "20260921_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS figures (
            id UUID PRIMARY KEY,
            book_id UUID NOT NULL REFERENCES books(id) ON DELETE CASCADE,
            chapter_id UUID REFERENCES chapters(id) ON DELETE SET NULL,
            revision INTEGER NOT NULL,
            page INTEGER NOT NULL,
            ordinal INTEGER NOT NULL,
            gcs_uri TEXT NOT NULL,
            width INTEGER NOT NULL,
            height INTEGER NOT NULL,
            live BOOLEAN NOT NULL DEFAULT false,
            CONSTRAINT figures_rev_page_ord UNIQUE (book_id, revision, page, ordinal)
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS figures_live_page_idx ON figures (book_id, live, page)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS figures")

"""initial learn schema

Revision ID: 20260916_0001
Revises:
Create Date: 2026-09-16
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20260916_0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        """
        CREATE TABLE boards (
          slug TEXT PRIMARY KEY,
          name TEXT NOT NULL
        )
        """
    )
    op.execute(
        """
        CREATE TABLE books (
          id            UUID PRIMARY KEY,
          board_slug    TEXT NOT NULL REFERENCES boards(slug),
          grade         INT  NOT NULL CHECK (grade BETWEEN 7 AND 12),
          subject       TEXT NOT NULL,
          subject_canon TEXT NOT NULL,
          title         TEXT NOT NULL,
          edition       TEXT NOT NULL DEFAULT '',
          language      TEXT NOT NULL DEFAULT 'en',
          status        TEXT NOT NULL DEFAULT 'draft',
          revision      INT  NOT NULL DEFAULT 0,
          draft_revision INT,
          created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
          updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
          UNIQUE (board_slug, grade, subject_canon, title, edition, language)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE chapters (
          id              UUID PRIMARY KEY,
          book_id         UUID NOT NULL REFERENCES books(id) ON DELETE CASCADE,
          revision        INT  NOT NULL,
          number          INT  NOT NULL DEFAULT 0,
          title           TEXT NOT NULL,
          start_page      INT,
          end_page        INT,
          title_embedding VECTOR(768),
          UNIQUE (book_id, number, revision)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE chunks (
          id          UUID PRIMARY KEY,
          chapter_id  UUID NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
          book_id     UUID NOT NULL REFERENCES books(id) ON DELETE CASCADE,
          ordinal     INT  NOT NULL,
          text        TEXT NOT NULL,
          token_count INT,
          page_start  INT,
          page_end    INT,
          embedding   VECTOR(768) NOT NULL,
          revision    INT  NOT NULL,
          live        BOOLEAN NOT NULL DEFAULT FALSE
        )
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX chunks_live_ord_uidx
          ON chunks (chapter_id, ordinal) WHERE live
        """
    )
    op.execute("CREATE INDEX chunks_filter_idx ON chunks (book_id, chapter_id, live)")
    op.execute("CREATE INDEX chunks_revision_idx ON chunks (book_id, revision)")
    op.execute(
        """
        CREATE INDEX chunks_embedding_hnsw ON chunks
          USING hnsw (embedding vector_cosine_ops)
        """
    )
    op.execute("CREATE INDEX chapters_title_trgm ON chapters USING gin (title gin_trgm_ops)")
    op.execute("CREATE INDEX books_gs_idx ON books (board_slug, grade, subject_canon, status)")
    op.execute(
        """
        CREATE TABLE ingest_jobs (
          id               UUID PRIMARY KEY,
          book_id          UUID REFERENCES books(id),
          gcs_uri          TEXT NOT NULL,
          requested_by     TEXT NOT NULL,
          status           TEXT NOT NULL,
          revision_written INT,
          idempotency_key  TEXT NOT NULL,
          lease_owner      TEXT,
          leased_at        TIMESTAMPTZ,
          chapter_map      JSONB,
          stats            JSONB,
          error            TEXT,
          created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
          finished_at      TIMESTAMPTZ
        )
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX ingest_jobs_idemp_active_uidx
          ON ingest_jobs (idempotency_key)
          WHERE status IN ('queued', 'running')
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS ingest_jobs")
    op.execute("DROP TABLE IF EXISTS chunks")
    op.execute("DROP TABLE IF EXISTS chapters")
    op.execute("DROP TABLE IF EXISTS books")
    op.execute("DROP TABLE IF EXISTS boards")

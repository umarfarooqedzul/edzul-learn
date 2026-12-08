"""seed CBSE board

Revision ID: 20260919_0002
Revises: 20260916_0001
Create Date: 2026-09-19
"""

from typing import Sequence, Union

from alembic import op

revision: str = "20260919_0002"
down_revision: Union[str, Sequence[str], None] = "20260916_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        INSERT INTO boards (slug, name)
        VALUES ('cbse', 'CBSE')
        ON CONFLICT (slug) DO NOTHING
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM boards WHERE slug = 'cbse'")

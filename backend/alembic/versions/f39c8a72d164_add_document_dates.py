"""add document dates

Revision ID: f39c8a72d164
Revises: 8d4a2c1f7b90
Create Date: 2026-07-21
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f39c8a72d164"
down_revision: Union[str, None] = "8d4a2c1f7b90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "company_documents",
        sa.Column("document_date", sa.Date(), nullable=True),
    )
    op.add_column(
        "company_documents",
        sa.Column("fiscal_period", sa.String(length=16), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("company_documents", "fiscal_period")
    op.drop_column("company_documents", "document_date")

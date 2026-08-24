"""add yearly financials

Revision ID: 8d4a2c1f7b90
Revises: 62136f375231
Create Date: 2026-07-21
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "8d4a2c1f7b90"
down_revision: Union[str, None] = "62136f375231"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "yearly_financials",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("period", sa.String(length=32), nullable=False),
        sa.Column("sales", sa.Float(), nullable=True),
        sa.Column("pat", sa.Float(), nullable=True),
        sa.Column(
            "basis",
            sa.String(length=16),
            server_default="standalone",
            nullable=False,
        ),
        sa.Column(
            "scraped_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=True,
        ),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "company_id",
            "basis",
            "year",
            name="uq_yearly_financial_company_basis_year",
        ),
    )
    op.create_index(
        "ix_yearly_financial_company_year",
        "yearly_financials",
        ["company_id", "year"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_yearly_financial_company_year", table_name="yearly_financials"
    )
    op.drop_table("yearly_financials")

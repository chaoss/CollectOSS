"""drop unused url and owner_id columns from repo table

Revision ID: 48
Revises: 47
Create Date: 2027-01-01 05:55:54.533730

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '48'
down_revision = '47'
branch_labels = None
depends_on = None


def upgrade():
    op.drop_column("repo", "url", schema="data")
    op.drop_column("repo", "owner_id", schema="data")


def downgrade():
    op.add_column(
        "repo",
        sa.Column("url", sa.VARCHAR(), autoincrement=False, nullable=True),
        schema="data",
    )
    op.add_column(
        "repo",
        sa.Column("owner_id", sa.Integer(), autoincrement=False, nullable=True),
        schema="data",
    )

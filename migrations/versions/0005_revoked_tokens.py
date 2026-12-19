"""Persist access-token revocations until expiry."""

import sqlalchemy as sa
from alembic import op


revision = "0005_revoked_tokens"
down_revision = "0004_admin_bootstrap"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("revoked_tokens"):
        op.create_table(
            "revoked_tokens",
            sa.Column("jti", sa.String(length=36), primary_key=True),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )
        op.create_index("ix_revoked_tokens_expires_at", "revoked_tokens", ["expires_at"])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("revoked_tokens"):
        op.drop_index("ix_revoked_tokens_expires_at", table_name="revoked_tokens")
        op.drop_table("revoked_tokens")

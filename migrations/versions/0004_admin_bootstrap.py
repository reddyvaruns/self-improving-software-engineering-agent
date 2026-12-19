"""Serialize one-time first administrator bootstrap."""

import sqlalchemy as sa
from alembic import op


revision = "0004_admin_bootstrap"
down_revision = "0003_approval_operations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("admin_bootstrap_state"):
        op.create_table(
            "admin_bootstrap_state",
            sa.Column("id", sa.String(length=32), primary_key=True),
            sa.Column("admin_bootstrapped", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    elif "admin_bootstrapped" not in {column["name"] for column in inspector.get_columns("admin_bootstrap_state")}:
        raise RuntimeError("Existing admin_bootstrap_state table is missing required columns")
    # Existing databases must never promote a later registrant just because they
    # predate this singleton row.
    op.execute(sa.text(
        "INSERT INTO admin_bootstrap_state (id, admin_bootstrapped) "
        "SELECT 'primary', CASE WHEN EXISTS (SELECT 1 FROM users) THEN true ELSE false END "
        "WHERE NOT EXISTS (SELECT 1 FROM admin_bootstrap_state WHERE id = 'primary')"
    ))
    op.execute(sa.text(
        "UPDATE admin_bootstrap_state SET admin_bootstrapped = true "
        "WHERE id = 'primary' AND EXISTS (SELECT 1 FROM users)"
    ))


def downgrade() -> None:
    op.drop_table("admin_bootstrap_state")

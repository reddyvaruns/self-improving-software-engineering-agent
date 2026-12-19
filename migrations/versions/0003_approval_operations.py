"""Durable approval filesystem operation journal."""

import sqlalchemy as sa
from alembic import op


revision = "0003_approval_operations"
down_revision = "0002_execution_reliability"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("approval_operations"):
        op.create_table(
            "approval_operations",
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column("approval_id", sa.String(length=36),
                      sa.ForeignKey("approval_requests.id", ondelete="CASCADE"), nullable=False),
            sa.Column("reviewer_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("state", sa.String(length=24), nullable=False, server_default="prepared"),
            sa.Column("snapshot_name", sa.String(length=160), nullable=False),
            sa.Column("decision_note", sa.Text(), nullable=False, server_default=""),
            sa.Column("error_type", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.UniqueConstraint("approval_id", name="uq_approval_operation_once"),
        )
        inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("approval_operations")}
    if "decision_note" not in columns:
        op.add_column("approval_operations", sa.Column("decision_note", sa.Text(),
                                                         nullable=False, server_default=""))
        op.alter_column("approval_operations", "decision_note", server_default=None)
        columns.add("decision_note")
    expected = {"id", "approval_id", "reviewer_id", "state", "snapshot_name", "decision_note",
                "error_type", "created_at", "updated_at"}
    if not expected.issubset(columns):
        raise RuntimeError("Existing approval_operations table is missing required columns")
    uniques = {constraint.get("name") for constraint in inspector.get_unique_constraints("approval_operations")}
    if "uq_approval_operation_once" not in uniques:
        op.create_unique_constraint("uq_approval_operation_once", "approval_operations", ["approval_id"])
    indexes = {index.get("name") for index in inspector.get_indexes("approval_operations")}
    for name, column in (("ix_approval_operations_approval_id", "approval_id"),
                         ("ix_approval_operations_state", "state")):
        if name not in indexes:
            op.create_index(name, "approval_operations", [column])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("approval_operations"):
        op.drop_index("ix_approval_operations_state", table_name="approval_operations")
        op.drop_index("ix_approval_operations_approval_id", table_name="approval_operations")
        op.drop_table("approval_operations")

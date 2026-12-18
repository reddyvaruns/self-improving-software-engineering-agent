"""Task checkpoints, test worker heartbeats, and single approval decisions."""

import sqlalchemy as sa
from alembic import op


revision = "0002_execution_reliability"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    task_columns = {column["name"] for column in inspector.get_columns("tasks")}
    if "checkpoint" not in task_columns:
        op.add_column("tasks", sa.Column("checkpoint", sa.JSON(), nullable=False,
                                          server_default=sa.text("'{}'")))
        op.alter_column("tasks", "checkpoint", server_default=None)
    if "checkpoint_node" not in task_columns:
        op.add_column("tasks", sa.Column("checkpoint_node", sa.String(length=64), nullable=True))

    test_columns = {column["name"] for column in inspector.get_columns("test_runs")}
    if "updated_at" not in test_columns:
        op.add_column("test_runs", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                                              server_default=sa.func.now()))
        op.alter_column("test_runs", "updated_at", server_default=None)

    approval_uniques = {constraint.get("name") for constraint in inspector.get_unique_constraints("approval_decisions")}
    if "uq_approval_decision_once" not in approval_uniques:
        op.create_unique_constraint("uq_approval_decision_once", "approval_decisions", ["approval_id"])


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    approval_uniques = {constraint.get("name") for constraint in inspector.get_unique_constraints("approval_decisions")}
    if "uq_approval_decision_once" in approval_uniques:
        op.drop_constraint("uq_approval_decision_once", "approval_decisions", type_="unique")
    task_columns = {column["name"] for column in inspector.get_columns("tasks")}
    if "checkpoint_node" in task_columns:
        op.drop_column("tasks", "checkpoint_node")
    if "checkpoint" in task_columns:
        op.drop_column("tasks", "checkpoint")
    test_columns = {column["name"] for column in inspector.get_columns("test_runs")}
    if "updated_at" in test_columns:
        op.drop_column("test_runs", "updated_at")

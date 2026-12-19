"""Add durable cursor for independent workflow observation."""

from alembic import op
import sqlalchemy as sa


revision = "0009_workflow_observer_cursor"
down_revision = "0008_agent_incidents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not sa.inspect(op.get_bind()).has_table("workflow_observer_cursors"):
        op.create_table(
            "workflow_observer_cursors",
            sa.Column("worker_id", sa.String(length=64), nullable=False),
            sa.Column("last_event_id", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
            sa.PrimaryKeyConstraint("worker_id"),
        )
    op.execute(sa.text(
        "INSERT INTO workflow_observer_cursors (worker_id, last_event_id, updated_at) "
        "SELECT 'workflow-observer', 0, CURRENT_TIMESTAMP "
        "WHERE NOT EXISTS (SELECT 1 FROM workflow_observer_cursors WHERE worker_id = 'workflow-observer')"
    ))


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("workflow_observer_cursors"):
        op.drop_table("workflow_observer_cursors")

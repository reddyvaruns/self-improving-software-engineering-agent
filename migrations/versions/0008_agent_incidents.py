"""Persist redacted workflow failure observations for each project owner."""

from alembic import op
import sqlalchemy as sa

revision = "0008_agent_incidents"
down_revision = "0007_scoped_audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("agent_incidents"):
        op.create_table(
            "agent_incidents",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("task_id", sa.String(length=36), nullable=False),
            sa.Column("category", sa.String(length=64), nullable=False),
            sa.Column("severity", sa.String(length=24), nullable=False),
            sa.Column("stage", sa.String(length=64), nullable=False),
            sa.Column("summary", sa.String(length=500), nullable=False),
            sa.Column("evidence", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("task_id", "category", name="uq_agent_incident_task_category"),
        )
    indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("agent_incidents")}
    for name, column in (("ix_agent_incidents_user_id", "user_id"),
                         ("ix_agent_incidents_project_id", "project_id"),
                         ("ix_agent_incidents_task_id", "task_id"),
                         ("ix_agent_incidents_category", "category")):
        if name not in indexes:
            op.create_index(name, "agent_incidents", [column])


def downgrade() -> None:
    if sa.inspect(op.get_bind()).has_table("agent_incidents"):
        for name in ("ix_agent_incidents_category", "ix_agent_incidents_task_id",
                     "ix_agent_incidents_project_id", "ix_agent_incidents_user_id"):
            op.drop_index(name, table_name="agent_incidents")
        op.drop_table("agent_incidents")

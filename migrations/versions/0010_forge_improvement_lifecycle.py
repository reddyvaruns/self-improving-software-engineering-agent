"""Persist internal Forge proposals, immutable versions, and deployments."""

from alembic import op
import sqlalchemy as sa


revision = "0010_forge_improvement_lifecycle"
down_revision = "0009_workflow_observer_cursor"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("improvement_proposals"):
        op.create_table(
            "improvement_proposals",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("category", sa.String(64), nullable=False),
            sa.Column("root_cause", sa.JSON(), nullable=False),
            sa.Column("evidence", sa.JSON(), nullable=False),
            sa.Column("candidate_changes", sa.JSON(), nullable=False),
            sa.Column("baseline_version_id", sa.String(36)),
            sa.Column("candidate_version_id", sa.String(36)),
            sa.Column("benchmark", sa.JSON(), nullable=False),
            sa.Column("comparison", sa.JSON(), nullable=False),
            sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("reviewed_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("reviewer_decision", sa.String(24), nullable=False, server_default="pending"),
            sa.Column("reviewer_note", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    inspector = sa.inspect(bind)
    if not inspector.has_table("forge_agent_versions"):
        op.create_table(
            "forge_agent_versions",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("version_number", sa.Integer(), nullable=False, unique=True),
            sa.Column("proposal_id", sa.String(36), sa.ForeignKey("improvement_proposals.id", ondelete="SET NULL"), unique=True),
            sa.Column("snapshot", sa.JSON(), nullable=False),
            sa.Column("snapshot_sha256", sa.String(64), nullable=False, unique=True),
            sa.Column("approved_by", sa.String(36), sa.ForeignKey("users.id", ondelete="SET NULL")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    inspector = sa.inspect(bind)
    if not inspector.has_table("forge_agent_runtime_state"):
        op.create_table(
            "forge_agent_runtime_state",
            sa.Column("id", sa.String(32), primary_key=True),
            sa.Column("active_version_id", sa.String(36), sa.ForeignKey("forge_agent_versions.id", ondelete="RESTRICT")),
            sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    inspector = sa.inspect(bind)
    if not inspector.has_table("forge_agent_deployments"):
        op.create_table(
            "forge_agent_deployments",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("proposal_id", sa.String(36), sa.ForeignKey("improvement_proposals.id", ondelete="CASCADE"), nullable=False),
            sa.Column("target_version_id", sa.String(36), sa.ForeignKey("forge_agent_versions.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("previous_version_id", sa.String(36), sa.ForeignKey("forge_agent_versions.id", ondelete="RESTRICT")),
            sa.Column("state", sa.String(24), nullable=False),
            sa.Column("initiated_by", sa.String(36), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("error", sa.String(240), nullable=False, server_default=""),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("finished_at", sa.DateTime(timezone=True)),
        )
    for table, column, name in (
        ("improvement_proposals", "status", "ix_improvement_proposals_status"),
        ("improvement_proposals", "category", "ix_improvement_proposals_category"),
        ("forge_agent_deployments", "proposal_id", "ix_forge_agent_deployments_proposal_id"),
        ("forge_agent_deployments", "state", "ix_forge_agent_deployments_state"),
    ):
        if not any(index["name"] == name for index in sa.inspect(bind).get_indexes(table)):
            op.create_index(name, table, [column])


def downgrade() -> None:
    bind = op.get_bind()
    for table in ("forge_agent_deployments", "forge_agent_runtime_state", "forge_agent_versions", "improvement_proposals"):
        if sa.inspect(bind).has_table(table):
            op.drop_table(table)

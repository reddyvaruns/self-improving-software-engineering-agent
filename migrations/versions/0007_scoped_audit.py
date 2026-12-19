"""Attach audit records to their owning project and task when applicable."""

from alembic import op
import sqlalchemy as sa

revision = "0007_scoped_audit"
down_revision = "0006_owner_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("audit_logs")}
    if "project_id" not in columns:
        with op.batch_alter_table("audit_logs") as batch:
            batch.add_column(sa.Column("project_id", sa.String(length=36), nullable=True))
            batch.create_foreign_key("fk_audit_logs_project_id_projects", "projects", ["project_id"], ["id"], ondelete="SET NULL")
            batch.create_index("ix_audit_logs_project_id", ["project_id"])
    if "task_id" not in columns:
        with op.batch_alter_table("audit_logs") as batch:
            batch.add_column(sa.Column("task_id", sa.String(length=36), nullable=True))
            batch.create_foreign_key("fk_audit_logs_task_id_tasks", "tasks", ["task_id"], ["id"], ondelete="SET NULL")
            batch.create_index("ix_audit_logs_task_id", ["task_id"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("audit_logs")}
    if "task_id" in columns:
        with op.batch_alter_table("audit_logs") as batch:
            batch.drop_index("ix_audit_logs_task_id")
            batch.drop_constraint("fk_audit_logs_task_id_tasks", type_="foreignkey")
            batch.drop_column("task_id")
    if "project_id" in columns:
        with op.batch_alter_table("audit_logs") as batch:
            batch.drop_index("ix_audit_logs_project_id")
            batch.drop_constraint("fk_audit_logs_project_id_projects", type_="foreignkey")
            batch.drop_column("project_id")

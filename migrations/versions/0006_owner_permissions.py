"""Normalize existing accounts to standard user permissions and scope demo doctors."""

from alembic import op
import sqlalchemy as sa

revision = "0006_owner_permissions"
down_revision = "0005_revoked_tokens"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    if "updated_at" not in user_columns:
        op.add_column("users", sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True))
        op.execute(sa.text("UPDATE users SET updated_at = created_at WHERE updated_at IS NULL"))
        with op.batch_alter_table("users") as batch:
            batch.alter_column("updated_at", existing_type=sa.DateTime(timezone=True), nullable=False,
                               server_default=sa.func.now())
    # Existing accounts and all their records are retained; only legacy privilege labels change.
    op.execute(sa.text("UPDATE users SET role = 'engineer' WHERE role <> 'engineer'"))
    op.execute(sa.text("DELETE FROM roles WHERE name IN ('admin', 'reviewer')"))
    doctor_columns = {column["name"] for column in inspector.get_columns("demo_doctors")}
    if "owner_id" not in doctor_columns:
        with op.batch_alter_table("demo_doctors") as batch:
            batch.add_column(sa.Column("owner_id", sa.String(length=36), nullable=True))
            batch.create_foreign_key("fk_demo_doctors_owner_id_users", "users", ["owner_id"], ["id"], ondelete="CASCADE")
            batch.create_index("ix_demo_doctors_owner_id", ["owner_id"])
    if inspector.has_table("admin_bootstrap_state"):
        op.drop_table("admin_bootstrap_state")


def downgrade() -> None:
    # Do not recreate privileged bootstrap state or restore admin/reviewer labels.
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    doctor_columns = {column["name"] for column in inspector.get_columns("demo_doctors")}
    if "owner_id" in doctor_columns:
        with op.batch_alter_table("demo_doctors") as batch:
            batch.drop_index("ix_demo_doctors_owner_id")
            batch.drop_constraint("fk_demo_doctors_owner_id_users", type_="foreignkey")
            batch.drop_column("owner_id")
    user_columns = {column["name"] for column in inspector.get_columns("users")}
    if "updated_at" in user_columns:
        with op.batch_alter_table("users") as batch:
            batch.drop_column("updated_at")

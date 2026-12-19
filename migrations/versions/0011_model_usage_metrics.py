"""Persist provider-reported token usage and cost with model-call metrics."""

from alembic import op
import sqlalchemy as sa


revision = "0011_model_usage_metrics"
down_revision = "0010_forge_improvement_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("model_calls")}
    for name, column in (
        ("prompt_tokens", sa.Column("prompt_tokens", sa.Integer(), nullable=True)),
        ("completion_tokens", sa.Column("completion_tokens", sa.Integer(), nullable=True)),
        ("total_tokens", sa.Column("total_tokens", sa.Integer(), nullable=True)),
        ("cost_usd", sa.Column("cost_usd", sa.Float(), nullable=True)),
    ):
        if name not in columns:
            op.add_column("model_calls", column)


def downgrade() -> None:
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("model_calls")}
    for name in ("cost_usd", "total_tokens", "completion_tokens", "prompt_tokens"):
        if name in columns:
            op.drop_column("model_calls", name)

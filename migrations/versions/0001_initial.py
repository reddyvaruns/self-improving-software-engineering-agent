"""Initial application schema and structured memory table."""

from alembic import op

from app.db import Base
from app import models  # noqa: F401

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.create_all(bind=op.get_bind())
    op.execute("""
        INSERT INTO roles (name, description) VALUES
        ('admin', 'System administrator and project owner'),
        ('engineer', 'Project engineer'),
        ('reviewer', 'Authorized code-change reviewer')
        ON CONFLICT (name) DO NOTHING
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS agent_memories (
            id UUID PRIMARY KEY,
            memory_type TEXT NOT NULL,
            content TEXT NOT NULL,
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            vector_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (vector_status IN ('pending', 'indexed')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_agent_memories_type_created ON agent_memories (memory_type, created_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS agent_memories")
    Base.metadata.drop_all(bind=op.get_bind())

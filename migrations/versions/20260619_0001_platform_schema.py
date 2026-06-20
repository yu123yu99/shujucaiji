"""Establish the current platform schema as the Alembic baseline."""

from alembic import op

from src.db.models import Base


revision = "20260619_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    Base.metadata.create_all(bind=op.get_bind())


def downgrade() -> None:
    raise RuntimeError(
        "The platform baseline is non-destructive and cannot be downgraded automatically."
    )

"""Add relational dataset version snapshot tables."""

from alembic import op

from src.db.models import Base


revision = "20260619_0002"
down_revision = "20260619_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.tables["dataset_versions"].create(bind=bind, checkfirst=True)
    Base.metadata.tables["dataset_version_assets"].create(bind=bind, checkfirst=True)


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.tables["dataset_version_assets"].drop(bind=bind, checkfirst=True)
    Base.metadata.tables["dataset_versions"].drop(bind=bind, checkfirst=True)

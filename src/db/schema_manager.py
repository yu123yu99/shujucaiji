import logging

from src.db.models import Base


logger = logging.getLogger(__name__)


def ensure_declared_indexes(engine) -> None:
    for table in Base.metadata.sorted_tables:
        for index in table.indexes:
            index.create(bind=engine, checkfirst=True)
            logger.debug("Database index verified: %s", index.name)

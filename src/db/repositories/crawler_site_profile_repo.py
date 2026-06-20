import datetime
import json
from typing import Any

from src.db.models import CrawlerSiteProfileModel


def _serialize_profile(row: CrawlerSiteProfileModel) -> dict[str, Any]:
    return {
        "id": row.profile_id,
        "label": row.label,
        "description": row.description or "",
        "domain": row.domain,
        "config": json.loads(row.config_json or "{}"),
        "enabled": bool(row.enabled),
        "source": row.source,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


class CrawlerSiteProfileRepository:
    def __init__(self, db):
        self.db = db

    def upsert_profile(
        self,
        *,
        profile_id: str,
        label: str,
        description: str,
        domain: str,
        config: dict[str, Any],
        source: str = "preflight",
    ) -> dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            row = session.get(CrawlerSiteProfileModel, profile_id)
            if row is None:
                row = CrawlerSiteProfileModel(
                    profile_id=profile_id,
                    created_at=now,
                )
                session.add(row)
            row.label = label
            row.description = description
            row.domain = domain
            row.config_json = json.dumps(
                config,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            row.enabled = 1
            row.source = source
            row.updated_at = now
            session.flush()
            return _serialize_profile(row)

    def list_profiles(self, include_disabled: bool = False) -> list[dict[str, Any]]:
        session = self.db.Session()
        try:
            query = session.query(CrawlerSiteProfileModel)
            if not include_disabled:
                query = query.filter(CrawlerSiteProfileModel.enabled == 1)
            rows = query.order_by(CrawlerSiteProfileModel.profile_id.asc()).all()
            return [_serialize_profile(row) for row in rows]
        finally:
            self.db.Session.remove()

    def get_profile(self, profile_id: str) -> dict[str, Any]:
        session = self.db.Session()
        try:
            row = session.get(CrawlerSiteProfileModel, profile_id)
            return _serialize_profile(row) if row else {}
        finally:
            self.db.Session.remove()

    def set_enabled(self, profile_id: str, enabled: bool) -> dict[str, Any]:
        with self.db.session_scope() as session:
            row = session.get(CrawlerSiteProfileModel, profile_id)
            if row is None:
                return {}
            row.enabled = int(bool(enabled))
            row.updated_at = datetime.datetime.utcnow()
            session.flush()
            return _serialize_profile(row)

    def delete_profile(self, profile_id: str) -> bool:
        with self.db.session_scope() as session:
            row = session.get(CrawlerSiteProfileModel, profile_id)
            if row is None:
                return False
            session.delete(row)
            return True

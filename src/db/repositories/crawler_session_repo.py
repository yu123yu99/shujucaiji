import datetime
import json
from typing import Any

from src.db.models import CrawlerSessionProfileModel


def _serialize_profile(row: CrawlerSessionProfileModel) -> dict[str, Any]:
    return {
        "id": row.profile_id,
        "label": row.label,
        "allowed_domains": json.loads(row.allowed_domains or "[]"),
        "encrypted_state": bytes(row.encrypted_state),
        "enabled": bool(row.enabled),
        "source": row.source,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "last_verified_at": row.last_verified_at,
        "last_verification_status": row.last_verification_status,
    }


class CrawlerSessionRepository:
    def __init__(self, db):
        self.db = db

    def upsert_profile(
        self,
        *,
        profile_id: str,
        label: str,
        allowed_domains: list[str],
        encrypted_state: bytes,
        source: str,
    ) -> dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            row = session.get(CrawlerSessionProfileModel, profile_id)
            if row is None:
                row = CrawlerSessionProfileModel(
                    profile_id=profile_id,
                    created_at=now,
                )
                session.add(row)
            row.label = label
            row.allowed_domains = json.dumps(
                allowed_domains,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            row.encrypted_state = encrypted_state
            row.enabled = 1
            row.source = source
            row.updated_at = now
            row.last_verified_at = None
            row.last_verification_status = "not_verified"
            session.flush()
            return _serialize_profile(row)

    def list_profiles(self) -> list[dict[str, Any]]:
        session = self.db.Session()
        try:
            rows = (
                session.query(CrawlerSessionProfileModel)
                .order_by(CrawlerSessionProfileModel.profile_id.asc())
                .all()
            )
            return [_serialize_profile(row) for row in rows]
        finally:
            self.db.Session.remove()

    def get_profile(self, profile_id: str) -> dict[str, Any]:
        session = self.db.Session()
        try:
            row = session.get(CrawlerSessionProfileModel, profile_id)
            return _serialize_profile(row) if row else {}
        finally:
            self.db.Session.remove()

    def set_enabled(
        self,
        profile_id: str,
        enabled: bool,
    ) -> dict[str, Any]:
        with self.db.session_scope() as session:
            row = session.get(CrawlerSessionProfileModel, profile_id)
            if row is None:
                return {}
            row.enabled = int(bool(enabled))
            row.updated_at = datetime.datetime.utcnow()
            session.flush()
            return _serialize_profile(row)

    def set_verification_status(
        self,
        profile_id: str,
        status: str,
    ) -> dict[str, Any]:
        with self.db.session_scope() as session:
            row = session.get(CrawlerSessionProfileModel, profile_id)
            if row is None:
                return {}
            row.last_verified_at = datetime.datetime.utcnow()
            row.last_verification_status = status
            row.updated_at = datetime.datetime.utcnow()
            session.flush()
            return _serialize_profile(row)

    def delete_profile(self, profile_id: str) -> bool:
        with self.db.session_scope() as session:
            row = session.get(CrawlerSessionProfileModel, profile_id)
            if row is None:
                return False
            session.delete(row)
            return True

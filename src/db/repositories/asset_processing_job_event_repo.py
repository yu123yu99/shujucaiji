from __future__ import annotations

import datetime
import json
import uuid
from typing import Any, Dict, Optional

from src.db.models import AssetProcessingJobEventModel


def _dump_json(value: Optional[Dict[str, Any]]) -> str:
    return json.dumps(
        value or {},
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def _load_json(value: str | None) -> Dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _format_datetime(value: Optional[datetime.datetime]) -> Optional[str]:
    return value.isoformat(timespec="seconds") if value else None


def _serialize_event(row: AssetProcessingJobEventModel) -> Dict[str, Any]:
    return {
        "event_id": row.event_id,
        "job_id": row.job_id,
        "event_type": row.event_type,
        "worker_id": row.worker_id,
        "message": row.message or "",
        "details": _load_json(row.details_json),
        "created_at": _format_datetime(row.created_at),
    }


def record_job_event(
    session,
    *,
    job_id: str,
    event_type: str,
    worker_id: Optional[str],
    message: str,
    details: Optional[Dict[str, Any]] = None,
    created_at: Optional[datetime.datetime] = None,
) -> Dict[str, Any]:
    row = AssetProcessingJobEventModel(
        event_id=f"event_{uuid.uuid4().hex[:16]}",
        job_id=job_id,
        event_type=event_type,
        worker_id=worker_id,
        message=message,
        details_json=_dump_json(details),
        created_at=created_at or datetime.datetime.utcnow(),
    )
    session.add(row)
    session.flush()
    return _serialize_event(row)


class AssetProcessingJobEventRepository:
    """Read boundary for processing job audit timelines."""

    def __init__(self, db):
        self.db = db

    def list_events(self, *, job_id: str, limit: int) -> list[Dict[str, Any]]:
        session = self.db.Session()
        try:
            rows = (
                session.query(AssetProcessingJobEventModel)
                .filter(AssetProcessingJobEventModel.job_id == job_id)
                .order_by(
                    AssetProcessingJobEventModel.created_at.asc(),
                    AssetProcessingJobEventModel.id.asc(),
                )
                .limit(limit)
                .all()
            )
            return [_serialize_event(row) for row in rows]
        finally:
            self.db.Session.remove()

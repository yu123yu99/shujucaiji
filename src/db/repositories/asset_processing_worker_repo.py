from __future__ import annotations

import datetime
import json
from typing import Any, Dict, Optional

from src.db.models import AssetProcessingWorkerModel


def _dump_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _load_json(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return fallback
    return parsed


def _format_datetime(value: Optional[datetime.datetime]) -> Optional[str]:
    return value.isoformat(timespec="seconds") if value else None


def _worker_status(
    row: AssetProcessingWorkerModel,
    *,
    now: datetime.datetime,
    offline_after_seconds: int,
) -> str:
    cutoff = now - datetime.timedelta(seconds=offline_after_seconds)
    return "online" if row.last_seen_at and row.last_seen_at >= cutoff else "offline"


def _serialize_worker(
    row: AssetProcessingWorkerModel,
    *,
    now: datetime.datetime,
    offline_after_seconds: int,
) -> Dict[str, Any]:
    return {
        "worker_id": row.worker_id,
        "display_name": row.display_name or row.worker_id,
        "operators": _load_json(row.operators_json, []),
        "modalities": _load_json(row.modalities_json, []),
        "metadata": _load_json(row.metadata_json, {}),
        "active_job_id": row.active_job_id,
        "status": _worker_status(
            row,
            now=now,
            offline_after_seconds=offline_after_seconds,
        ),
        "registered_at": _format_datetime(row.registered_at),
        "last_seen_at": _format_datetime(row.last_seen_at),
        "updated_at": _format_datetime(row.updated_at),
    }


class AssetProcessingWorkerRepository:
    """Persistence boundary for external processing worker presence and capability."""

    def __init__(self, db):
        self.db = db

    def register_worker(
        self,
        *,
        worker_id: str,
        display_name: Optional[str],
        operators: list[str],
        modalities: list[str],
        metadata: Dict[str, Any],
        offline_after_seconds: int,
    ) -> Dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            row = (
                session.query(AssetProcessingWorkerModel)
                .filter(AssetProcessingWorkerModel.worker_id == worker_id)
                .with_for_update()
                .first()
            )
            if not row:
                row = AssetProcessingWorkerModel(
                    worker_id=worker_id,
                    registered_at=now,
                )
                session.add(row)
            row.display_name = display_name
            row.operators_json = _dump_json(operators)
            row.modalities_json = _dump_json(modalities)
            row.metadata_json = _dump_json(metadata)
            row.last_seen_at = now
            row.updated_at = now
            session.flush()
            return _serialize_worker(
                row,
                now=now,
                offline_after_seconds=offline_after_seconds,
            )

    def heartbeat_worker(
        self,
        *,
        worker_id: str,
        active_job_id: Optional[str],
        metadata: Optional[Dict[str, Any]],
        offline_after_seconds: int,
    ) -> Dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            row = (
                session.query(AssetProcessingWorkerModel)
                .filter(AssetProcessingWorkerModel.worker_id == worker_id)
                .with_for_update()
                .first()
            )
            if not row:
                return {"error": "worker_not_found", "worker": None}
            row.active_job_id = active_job_id
            if metadata is not None:
                row.metadata_json = _dump_json(metadata)
            row.last_seen_at = now
            row.updated_at = now
            session.flush()
            return {
                "error": None,
                "worker": _serialize_worker(
                    row,
                    now=now,
                    offline_after_seconds=offline_after_seconds,
                ),
            }

    def get_worker(
        self,
        worker_id: str,
        *,
        offline_after_seconds: int,
    ) -> Dict[str, Any]:
        session = self.db.Session()
        try:
            row = (
                session.query(AssetProcessingWorkerModel)
                .filter(AssetProcessingWorkerModel.worker_id == worker_id)
                .first()
            )
            if not row:
                return {}
            return _serialize_worker(
                row,
                now=datetime.datetime.utcnow(),
                offline_after_seconds=offline_after_seconds,
            )
        finally:
            self.db.Session.remove()

    def list_workers(
        self,
        *,
        limit: int,
        offline_after_seconds: int,
        operator_name: Optional[str] = None,
        modality: Optional[str] = None,
        status: Optional[str] = None,
    ) -> list[Dict[str, Any]]:
        session = self.db.Session()
        try:
            now = datetime.datetime.utcnow()
            rows = (
                session.query(AssetProcessingWorkerModel)
                .order_by(
                    AssetProcessingWorkerModel.last_seen_at.desc(),
                    AssetProcessingWorkerModel.worker_id.asc(),
                )
                .all()
            )
            items = [
                _serialize_worker(
                    row,
                    now=now,
                    offline_after_seconds=offline_after_seconds,
                )
                for row in rows
            ]
            if operator_name:
                items = [
                    item for item in items if operator_name in item["operators"]
                ]
            if modality:
                items = [item for item in items if modality in item["modalities"]]
            if status:
                items = [item for item in items if item["status"] == status]
            return items[:limit]
        finally:
            self.db.Session.remove()

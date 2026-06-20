from __future__ import annotations

import datetime
import json
import uuid
from typing import Any, Dict, Optional

from sqlalchemy import or_

from src.db.models import (
    AssetModel,
    AssetProcessingJobModel,
    AssetWorkspaceMembershipModel,
)
from src.db.repositories.asset_processing_job_event_repo import record_job_event


def _load_json(value: str | None) -> Dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _dump_json(value: Optional[Dict[str, Any]]) -> str:
    return json.dumps(
        value or {},
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def _format_datetime(value: Optional[datetime.datetime]) -> Optional[str]:
    return value.isoformat(timespec="seconds") if value else None


def _serialize_job(row: AssetProcessingJobModel) -> Dict[str, Any]:
    return {
        "job_id": row.job_id,
        "asset_id": row.asset_id,
        "output_asset_id": row.output_asset_id,
        "operator_name": row.operator_name,
        "operator_version": row.operator_version,
        "parameters": _load_json(row.parameters_json),
        "metrics": _load_json(row.metrics_json),
        "error_details": _load_json(row.error_details_json),
        "status": row.status,
        "source_status": row.source_status,
        "priority": int(row.priority or 0),
        "worker_id": row.worker_id,
        "attempt_count": int(row.attempt_count or 0),
        "max_attempts": int(row.max_attempts or 0),
        "message": row.message or "",
        "created_at": _format_datetime(row.created_at),
        "updated_at": _format_datetime(row.updated_at),
        "claimed_at": _format_datetime(row.claimed_at),
        "heartbeat_at": _format_datetime(row.heartbeat_at),
        "lease_expires_at": _format_datetime(row.lease_expires_at),
        "completed_at": _format_datetime(row.completed_at),
    }


class AssetProcessingJobRepository:
    """Persistence and row-locking boundary for generic processing jobs."""

    def __init__(self, db):
        self.db = db

    def create_job(
        self,
        *,
        asset_id: str,
        operator_name: str,
        operator_version: Optional[str],
        parameters: Dict[str, Any],
        priority: int,
        max_attempts: int,
        queued_status: str,
        running_status: str,
        processing_asset_status: str,
        message: str,
    ) -> Dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            asset = (
                session.query(AssetModel)
                .filter(AssetModel.asset_id == asset_id)
                .with_for_update()
                .first()
            )
            if not asset:
                return {"error": "asset_not_found", "job": None}

            active = (
                session.query(AssetProcessingJobModel)
                .filter(
                    AssetProcessingJobModel.asset_id == asset_id,
                    AssetProcessingJobModel.status.in_([queued_status, running_status]),
                )
                .order_by(AssetProcessingJobModel.created_at.asc())
                .first()
            )
            if active:
                return {"error": "active_job", "job": _serialize_job(active)}

            row = AssetProcessingJobModel(
                job_id=f"process_{uuid.uuid4().hex[:16]}",
                asset_id=asset_id,
                output_asset_id=None,
                operator_name=operator_name,
                operator_version=operator_version,
                parameters_json=_dump_json(parameters),
                metrics_json="{}",
                error_details_json="{}",
                status=queued_status,
                source_status=asset.status,
                priority=priority,
                worker_id=None,
                attempt_count=0,
                max_attempts=max_attempts,
                message=message,
                created_at=now,
                updated_at=now,
            )
            asset.status = processing_asset_status
            session.add(row)
            session.flush()
            record_job_event(
                session,
                job_id=row.job_id,
                event_type="queued",
                worker_id=None,
                message=message,
                details={
                    "asset_id": asset_id,
                    "operator_name": operator_name,
                    "operator_version": operator_version,
                    "priority": priority,
                    "max_attempts": max_attempts,
                    "status": queued_status,
                    "source_status": row.source_status,
                },
                created_at=now,
            )
            return {"error": None, "job": _serialize_job(row)}

    def claim_next_job(
        self,
        *,
        worker_id: str,
        queued_status: str,
        running_status: str,
        failed_status: str,
        processing_asset_status: str,
        lease_seconds: int,
        operator_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            self._recover_expired_jobs(
                session,
                now=now,
                queued_status=queued_status,
                running_status=running_status,
                failed_status=failed_status,
                processing_asset_status=processing_asset_status,
            )
            query = session.query(AssetProcessingJobModel).filter(
                AssetProcessingJobModel.status == queued_status
            )
            if operator_name:
                query = query.filter(
                    AssetProcessingJobModel.operator_name == operator_name
                )
            row = (
                query.order_by(
                    AssetProcessingJobModel.priority.desc(),
                    AssetProcessingJobModel.created_at.asc(),
                    AssetProcessingJobModel.id.asc(),
                )
                .with_for_update(skip_locked=True)
                .first()
            )
            if not row:
                return {}
            row.status = running_status
            row.worker_id = worker_id
            row.attempt_count = int(row.attempt_count or 0) + 1
            row.claimed_at = now
            row.heartbeat_at = now
            row.lease_expires_at = now + datetime.timedelta(seconds=lease_seconds)
            row.updated_at = now
            row.message = f"Processing job claimed by worker {worker_id}."
            session.flush()
            record_job_event(
                session,
                job_id=row.job_id,
                event_type="claimed",
                worker_id=worker_id,
                message=row.message,
                details={
                    "status": running_status,
                    "attempt_count": int(row.attempt_count or 0),
                    "max_attempts": int(row.max_attempts or 0),
                    "lease_expires_at": _format_datetime(row.lease_expires_at),
                },
                created_at=now,
            )
            return _serialize_job(row)

    def recover_expired_jobs(
        self,
        *,
        queued_status: str,
        running_status: str,
        failed_status: str,
        processing_asset_status: str,
        limit: int,
    ) -> Dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            counts = self._recover_expired_jobs(
                session,
                now=now,
                queued_status=queued_status,
                running_status=running_status,
                failed_status=failed_status,
                processing_asset_status=processing_asset_status,
                limit=limit,
            )
        return {
            **counts,
            "recovered_count": counts["requeued_count"] + counts["failed_count"],
            "limit": limit,
            "scanned_at": _format_datetime(now),
        }

    def heartbeat_job(
        self,
        *,
        job_id: str,
        worker_id: str,
        lease_seconds: int,
        running_status: str,
    ) -> Dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            row = (
                session.query(AssetProcessingJobModel)
                .filter(AssetProcessingJobModel.job_id == job_id)
                .with_for_update()
                .first()
            )
            if not row:
                return {"error": "job_not_found", "job": None}
            if row.status != running_status:
                return {"error": "invalid_status", "job": _serialize_job(row)}
            if row.worker_id != worker_id:
                return {"error": "worker_mismatch", "job": _serialize_job(row)}
            if self._lease_is_expired(row, now):
                return {"error": "lease_expired", "job": _serialize_job(row)}

            row.heartbeat_at = now
            row.lease_expires_at = now + datetime.timedelta(seconds=lease_seconds)
            row.updated_at = now
            row.message = f"Processing lease renewed by worker {worker_id}."
            session.flush()
            record_job_event(
                session,
                job_id=row.job_id,
                event_type="heartbeat",
                worker_id=worker_id,
                message=row.message,
                details={
                    "status": running_status,
                    "lease_expires_at": _format_datetime(row.lease_expires_at),
                },
                created_at=now,
            )
            return {"error": None, "job": _serialize_job(row)}

    def complete_job(
        self,
        *,
        job_id: str,
        worker_id: str,
        output_asset_id: str,
        metrics: Dict[str, Any],
        running_status: str,
        completed_status: str,
        processing_asset_status: str,
        message: str,
    ) -> Dict[str, Any]:
        return self._finish_job(
            job_id=job_id,
            worker_id=worker_id,
            target_status=completed_status,
            required_status=running_status,
            processing_asset_status=processing_asset_status,
            output_asset_id=output_asset_id,
            metrics=metrics,
            error_details={},
            message=message,
        )

    def fail_job(
        self,
        *,
        job_id: str,
        worker_id: str,
        message: str,
        error_details: Dict[str, Any],
        running_status: str,
        failed_status: str,
        processing_asset_status: str,
    ) -> Dict[str, Any]:
        return self._finish_job(
            job_id=job_id,
            worker_id=worker_id,
            target_status=failed_status,
            required_status=running_status,
            processing_asset_status=processing_asset_status,
            output_asset_id=None,
            metrics={},
            error_details=error_details,
            message=message,
        )

    def retry_job(
        self,
        *,
        job_id: str,
        failed_status: str,
        queued_status: str,
        running_status: str,
        processing_asset_status: str,
        message: str,
    ) -> Dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            row = (
                session.query(AssetProcessingJobModel)
                .filter(AssetProcessingJobModel.job_id == job_id)
                .with_for_update()
                .first()
            )
            if not row:
                return {"error": "job_not_found", "job": None}
            if row.status != failed_status:
                return {"error": "invalid_status", "job": _serialize_job(row)}

            asset = (
                session.query(AssetModel)
                .filter(AssetModel.asset_id == row.asset_id)
                .with_for_update()
                .first()
            )
            if not asset:
                return {"error": "asset_not_found", "job": _serialize_job(row)}
            active = (
                session.query(AssetProcessingJobModel)
                .filter(
                    AssetProcessingJobModel.asset_id == row.asset_id,
                    AssetProcessingJobModel.id != row.id,
                    AssetProcessingJobModel.status.in_([queued_status, running_status]),
                )
                .order_by(AssetProcessingJobModel.created_at.asc())
                .first()
            )
            if active:
                return {"error": "active_job", "job": _serialize_job(active)}
            if asset.status != row.source_status:
                return {"error": "source_status_changed", "job": _serialize_job(row)}

            previous_attempt_count = int(row.attempt_count or 0)
            row.status = queued_status
            row.worker_id = None
            row.attempt_count = 0
            row.output_asset_id = None
            row.metrics_json = "{}"
            row.error_details_json = "{}"
            row.message = message
            row.updated_at = now
            row.claimed_at = None
            row.heartbeat_at = None
            row.lease_expires_at = None
            row.completed_at = None
            asset.status = processing_asset_status
            session.flush()
            record_job_event(
                session,
                job_id=row.job_id,
                event_type="manual_retry_queued",
                worker_id=None,
                message=message,
                details={
                    "status": queued_status,
                    "previous_attempt_count": previous_attempt_count,
                    "max_attempts": int(row.max_attempts or 0),
                },
                created_at=now,
            )
            return {"error": None, "job": _serialize_job(row)}

    def _finish_job(
        self,
        *,
        job_id: str,
        worker_id: str,
        target_status: str,
        required_status: str,
        processing_asset_status: str,
        output_asset_id: Optional[str],
        metrics: Dict[str, Any],
        error_details: Dict[str, Any],
        message: str,
    ) -> Dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            row = (
                session.query(AssetProcessingJobModel)
                .filter(AssetProcessingJobModel.job_id == job_id)
                .with_for_update()
                .first()
            )
            if not row:
                return {"error": "job_not_found", "job": None}
            if row.status == target_status:
                same_worker = row.worker_id == worker_id
                same_output = row.output_asset_id == output_asset_id
                if same_worker and same_output:
                    return {"error": None, "job": _serialize_job(row)}
                return {"error": "invalid_status", "job": _serialize_job(row)}
            if row.status != required_status:
                return {"error": "invalid_status", "job": _serialize_job(row)}
            if row.worker_id != worker_id:
                return {"error": "worker_mismatch", "job": _serialize_job(row)}
            if self._lease_is_expired(row, now):
                return {"error": "lease_expired", "job": _serialize_job(row)}

            if output_asset_id:
                output = session.get(AssetModel, output_asset_id)
                if not output:
                    return {"error": "output_not_found", "job": _serialize_job(row)}
                if output.parent_asset_id != row.asset_id:
                    return {"error": "output_lineage_mismatch", "job": _serialize_job(row)}

            source = session.get(AssetModel, row.asset_id)
            if source and source.status == processing_asset_status:
                source.status = row.source_status

            row.status = target_status
            row.output_asset_id = output_asset_id
            row.metrics_json = _dump_json(metrics)
            row.error_details_json = _dump_json(error_details)
            row.message = message
            row.updated_at = now
            row.lease_expires_at = None
            row.completed_at = now
            session.flush()
            record_job_event(
                session,
                job_id=row.job_id,
                event_type="completed" if output_asset_id else "failed",
                worker_id=worker_id,
                message=message,
                details={
                    "status": target_status,
                    "output_asset_id": output_asset_id,
                    "metrics": metrics,
                    "error_details": error_details,
                },
                created_at=now,
            )
            return {"error": None, "job": _serialize_job(row)}

    def _recover_expired_jobs(
        self,
        session,
        *,
        now: datetime.datetime,
        queued_status: str,
        running_status: str,
        failed_status: str,
        processing_asset_status: str,
        limit: Optional[int] = None,
    ) -> Dict[str, int]:
        query = (
            session.query(AssetProcessingJobModel)
            .filter(
                AssetProcessingJobModel.status == running_status,
                or_(
                    AssetProcessingJobModel.lease_expires_at.is_(None),
                    AssetProcessingJobModel.lease_expires_at <= now,
                ),
            )
            .order_by(AssetProcessingJobModel.id.asc())
        )
        if limit is not None:
            query = query.limit(limit)
        rows = query.with_for_update(skip_locked=True).all()
        requeued_count = 0
        failed_count = 0
        for row in rows:
            expired_worker_id = row.worker_id
            details = _load_json(row.error_details_json)
            details.update(
                {
                    "reason": "lease_expired",
                    "expired_worker_id": expired_worker_id,
                    "attempt_count": int(row.attempt_count or 0),
                }
            )
            row.error_details_json = _dump_json(details)
            row.heartbeat_at = None
            row.lease_expires_at = None
            row.updated_at = now

            if int(row.attempt_count or 0) < int(row.max_attempts or 1):
                requeued_count += 1
                row.status = queued_status
                row.worker_id = None
                row.claimed_at = None
                row.message = "Worker lease expired; processing job requeued."
                record_job_event(
                    session,
                    job_id=row.job_id,
                    event_type="lease_expired_requeued",
                    worker_id=expired_worker_id,
                    message=row.message,
                    details={
                        "status": queued_status,
                        "expired_worker_id": expired_worker_id,
                        "attempt_count": int(row.attempt_count or 0),
                        "max_attempts": int(row.max_attempts or 0),
                    },
                    created_at=now,
                )
                continue

            failed_count += 1
            row.status = failed_status
            row.message = "Worker lease expired and retry attempts were exhausted."
            row.completed_at = now
            self._restore_source_status(
                session,
                row,
                processing_asset_status=processing_asset_status,
            )
            record_job_event(
                session,
                job_id=row.job_id,
                event_type="lease_expired_failed",
                worker_id=expired_worker_id,
                message=row.message,
                details={
                    "status": failed_status,
                    "expired_worker_id": expired_worker_id,
                    "attempt_count": int(row.attempt_count or 0),
                    "max_attempts": int(row.max_attempts or 0),
                },
                created_at=now,
            )
        session.flush()
        return {
            "requeued_count": requeued_count,
            "failed_count": failed_count,
        }

    @staticmethod
    def _lease_is_expired(
        row: AssetProcessingJobModel,
        now: datetime.datetime,
    ) -> bool:
        return row.lease_expires_at is None or row.lease_expires_at <= now

    @staticmethod
    def _restore_source_status(
        session,
        row: AssetProcessingJobModel,
        *,
        processing_asset_status: str,
    ) -> None:
        source = session.get(AssetModel, row.asset_id)
        if source and source.status == processing_asset_status:
            source.status = row.source_status

    def get_job(self, job_id: str) -> Dict[str, Any]:
        session = self.db.Session()
        try:
            row = (
                session.query(AssetProcessingJobModel)
                .filter(AssetProcessingJobModel.job_id == job_id)
                .first()
            )
            return _serialize_job(row) if row else {}
        finally:
            self.db.Session.remove()

    def list_jobs(
        self,
        *,
        limit: int,
        asset_id: Optional[str] = None,
        status: Optional[str] = None,
        workspace_id: Optional[str] = None,
    ) -> list[Dict[str, Any]]:
        session = self.db.Session()
        try:
            query = session.query(AssetProcessingJobModel)
            if workspace_id:
                query = query.join(
                    AssetWorkspaceMembershipModel,
                    AssetWorkspaceMembershipModel.asset_id
                    == AssetProcessingJobModel.asset_id,
                ).filter(
                    AssetWorkspaceMembershipModel.workspace_id == workspace_id
                )
            if asset_id:
                query = query.filter(AssetProcessingJobModel.asset_id == asset_id)
            if status:
                query = query.filter(AssetProcessingJobModel.status == status)
            rows = (
                query.order_by(
                    AssetProcessingJobModel.created_at.desc(),
                    AssetProcessingJobModel.id.desc(),
                )
                .limit(limit)
                .all()
            )
            return [_serialize_job(row) for row in rows]
        finally:
            self.db.Session.remove()

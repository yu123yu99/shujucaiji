import datetime
import json
import uuid
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import or_

from src.db.models import CrawlerJobModel

RETRYABLE_CRAWLER_JOB_STATUSES = frozenset({"error", "blocked", "canceled", "empty"})


def _load_json(value: str | None) -> dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _dump_json(value: dict[str, Any] | None) -> str:
    return json.dumps(value or {}, ensure_ascii=False, separators=(",", ":"))


def _format_datetime(value: datetime.datetime | None) -> str:
    return value.isoformat(timespec="seconds") if value else ""


def _serialize_job(row: CrawlerJobModel) -> dict[str, Any]:
    return {
        "id": row.id,
        "job_id": row.job_id,
        "media_type": row.media_type,
        "target_url": row.target_url,
        "status": row.status,
        "stage": row.stage,
        "message": row.message,
        "request_options": _load_json(row.request_options_json),
        "source_governance": _load_json(row.source_governance_json),
        "diagnostics": _load_json(row.diagnostics_json),
        "manifest_path": row.manifest_path,
        "saved_count": row.saved_count,
        "imported_count": row.imported_count,
        "attempt_count": row.attempt_count or 0,
        "max_attempts": row.max_attempts or 1,
        "next_attempt_at": _format_datetime(row.next_attempt_at),
        "created_at": _format_datetime(row.created_at),
        "updated_at": _format_datetime(row.updated_at),
        "completed_at": _format_datetime(row.completed_at),
    }


class CrawlerJobRepository:
    def __init__(self, db):
        self.db = db

    def create_job(
        self,
        *,
        media_type: str,
        target_url: str,
        request_options: dict[str, Any] | None = None,
        source_governance: dict[str, Any] | None = None,
        status: str = "running",
        stage: str = "queued",
        message: str = "Crawler job accepted.",
        max_attempts: int = 1,
    ) -> dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            row = CrawlerJobModel(
                job_id=f"crawl_{uuid.uuid4().hex[:16]}",
                media_type=media_type,
                target_url=target_url,
                status=status,
                stage=stage,
                message=message,
                request_options_json=_dump_json(request_options),
                source_governance_json=_dump_json(source_governance),
                diagnostics_json="{}",
                attempt_count=0,
                max_attempts=max(1, int(max_attempts or 1)),
                next_attempt_at=None,
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            session.flush()
            return _serialize_job(row)

    def update_job(
        self,
        job_id: str,
        *,
        status: str,
        stage: str | None = None,
        message: str | None = None,
        saved_count: int | None = None,
        imported_count: int | None = None,
        diagnostics: dict[str, Any] | None = None,
        manifest_path: str | None = None,
        attempt_count: int | None = None,
        max_attempts: int | None = None,
        next_attempt_at: datetime.datetime | None = None,
        clear_next_attempt_at: bool = False,
        completed: bool = False,
    ) -> dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            row = session.query(CrawlerJobModel).filter_by(job_id=job_id).first()
            if row is None:
                return {}
            row.status = status
            if stage is not None:
                row.stage = stage
            if message is not None:
                row.message = message
            if saved_count is not None:
                row.saved_count = int(saved_count)
            if imported_count is not None:
                row.imported_count = int(imported_count)
            if diagnostics is not None:
                row.diagnostics_json = _dump_json(diagnostics)
            if manifest_path is not None:
                row.manifest_path = manifest_path
            if attempt_count is not None:
                row.attempt_count = max(0, int(attempt_count))
            if max_attempts is not None:
                row.max_attempts = max(1, int(max_attempts))
            if clear_next_attempt_at:
                row.next_attempt_at = None
            elif next_attempt_at is not None:
                row.next_attempt_at = next_attempt_at
            row.updated_at = now
            if completed:
                row.completed_at = now
            session.flush()
            return _serialize_job(row)

    def requeue_jobs(
        self,
        job_ids: list[str],
        *,
        max_attempts: int,
    ) -> dict[str, Any]:
        ordered_job_ids = list(dict.fromkeys(job_ids))
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            rows = (
                session.query(CrawlerJobModel)
                .filter(CrawlerJobModel.job_id.in_(ordered_job_ids))
                .with_for_update()
                .all()
            )
            rows_by_id = {row.job_id: row for row in rows}
            missing_job_ids = [job_id for job_id in ordered_job_ids if job_id not in rows_by_id]
            invalid_jobs = [
                {"job_id": job_id, "status": rows_by_id[job_id].status}
                for job_id in ordered_job_ids
                if job_id in rows_by_id
                and rows_by_id[job_id].status not in RETRYABLE_CRAWLER_JOB_STATUSES
            ]
            if missing_job_ids or invalid_jobs:
                return {
                    "items": [],
                    "missing_job_ids": missing_job_ids,
                    "invalid_jobs": invalid_jobs,
                }

            cloned_rows: list[tuple[str, CrawlerJobModel]] = []
            for job_id in ordered_job_ids:
                source = rows_by_id[job_id]
                clone = CrawlerJobModel(
                    job_id=f"crawl_{uuid.uuid4().hex[:16]}",
                    media_type=source.media_type,
                    target_url=source.target_url,
                    status="queued",
                    stage="queued",
                    message=f"Requeued from crawler job {job_id}.",
                    request_options_json=source.request_options_json or "{}",
                    source_governance_json=source.source_governance_json or "{}",
                    diagnostics_json="{}",
                    attempt_count=0,
                    max_attempts=max(1, int(max_attempts or 1)),
                    next_attempt_at=None,
                    created_at=now,
                    updated_at=now,
                )
                session.add(clone)
                cloned_rows.append((job_id, clone))

            session.flush()
            return {
                "items": [
                    {
                        "original_job_id": original_job_id,
                        "crawl_job": _serialize_job(clone),
                    }
                    for original_job_id, clone in cloned_rows
                ],
                "missing_job_ids": [],
                "invalid_jobs": [],
            }

    def record_failure_with_retry(
        self,
        job_id: str,
        *,
        message: str,
        stage: str,
        max_attempts: int,
        retry_delay_seconds: float,
    ) -> dict[str, Any]:
        now = datetime.datetime.utcnow()
        resolved_max_attempts = max(1, int(max_attempts or 1))
        retry_delay = max(0.0, float(retry_delay_seconds or 0.0))
        with self.db.session_scope() as session:
            row = session.query(CrawlerJobModel).filter_by(job_id=job_id).first()
            if row is None:
                return {}

            next_attempt_count = int(row.attempt_count or 0) + 1
            row.attempt_count = next_attempt_count
            row.max_attempts = resolved_max_attempts
            row.updated_at = now

            if next_attempt_count < resolved_max_attempts:
                row.status = "queued"
                row.stage = "retry_wait"
                row.message = (
                    f"{message} Retrying attempt "
                    f"{next_attempt_count + 1}/{resolved_max_attempts}."
                )
                row.next_attempt_at = now + datetime.timedelta(seconds=retry_delay)
                row.completed_at = None
                row.diagnostics_json = _dump_json({
                    "status": "retry_scheduled",
                    "stage": stage,
                    "message": message,
                    "attempt_count": next_attempt_count,
                    "max_attempts": resolved_max_attempts,
                    "next_attempt_at": _format_datetime(row.next_attempt_at),
                })
            else:
                row.status = "error"
                row.stage = stage
                row.message = message
                row.next_attempt_at = None
                row.completed_at = now
                row.diagnostics_json = _dump_json({
                    "status": "error",
                    "stage": stage,
                    "message": message,
                    "attempt_count": next_attempt_count,
                    "max_attempts": resolved_max_attempts,
                })

            session.flush()
            return _serialize_job(row)

    def get_job(self, job_id: str) -> dict[str, Any]:
        session = self.db.Session()
        try:
            row = session.query(CrawlerJobModel).filter_by(job_id=job_id).first()
            return _serialize_job(row) if row else {}
        finally:
            self.db.Session.remove()

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            row = session.query(CrawlerJobModel).filter_by(job_id=job_id).first()
            if row is None:
                return {}
            if row.status not in {"queued"}:
                return _serialize_job(row)
            row.status = "canceled"
            row.stage = "canceled"
            row.message = "Crawler job canceled before execution."
            row.next_attempt_at = None
            row.updated_at = now
            row.completed_at = now
            session.flush()
            return _serialize_job(row)

    def defer_queued_jobs_for_host(
        self,
        host: str,
        *,
        next_attempt_at: datetime.datetime,
        exclude_job_id: str | None = None,
    ) -> int:
        normalized_host = (host or "").strip().lower()
        if not normalized_host:
            return 0

        now = datetime.datetime.utcnow()
        deferred_count = 0
        with self.db.session_scope() as session:
            rows = session.query(CrawlerJobModel).filter(
                CrawlerJobModel.status == "queued",
            ).all()
            for row in rows:
                if exclude_job_id and row.job_id == exclude_job_id:
                    continue
                row_host = (urlparse(row.target_url).hostname or "").lower()
                if row_host != normalized_host:
                    continue
                row.stage = "domain_cooldown"
                row.message = f"Waiting for same-host crawl cooldown: {normalized_host}."
                row.next_attempt_at = next_attempt_at
                row.updated_at = now
                deferred_count += 1
            if deferred_count:
                session.flush()
        return deferred_count

    def claim_next_queued_job(
        self,
        *,
        media_type: str | None = None,
        batch_id: str | None = None,
    ) -> dict[str, Any]:
        now = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            query = session.query(CrawlerJobModel).filter(
                CrawlerJobModel.status == "queued",
                or_(
                    CrawlerJobModel.next_attempt_at.is_(None),
                    CrawlerJobModel.next_attempt_at <= now,
                ),
            )
            if media_type:
                query = query.filter(CrawlerJobModel.media_type == media_type)
            if batch_id:
                query = query.filter(CrawlerJobModel.request_options_json.contains(batch_id))
            row = (
                query.order_by(CrawlerJobModel.created_at.asc(), CrawlerJobModel.id.asc())
                .with_for_update()
                .first()
            )
            if row is None:
                return {}
            row.status = "running"
            row.stage = "request"
            row.message = "Executing queued crawler job."
            row.next_attempt_at = None
            row.updated_at = now
            session.flush()
            return _serialize_job(row)

    def list_jobs(
        self,
        *,
        limit: int = 20,
        media_type: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit or 20), 100))
        session = self.db.Session()
        try:
            query = session.query(CrawlerJobModel)
            if media_type:
                query = query.filter(CrawlerJobModel.media_type == media_type)
            if status:
                query = query.filter(CrawlerJobModel.status == status)
            rows = (
                query.order_by(CrawlerJobModel.created_at.desc(), CrawlerJobModel.id.desc())
                .limit(safe_limit)
                .all()
            )
            return [_serialize_job(row) for row in rows]
        finally:
            self.db.Session.remove()

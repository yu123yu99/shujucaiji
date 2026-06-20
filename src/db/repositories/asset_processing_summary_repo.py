from __future__ import annotations

import datetime
import json
from typing import Any, Dict

from sqlalchemy import func, or_

from src.db.models import (
    AssetModel,
    AssetProcessingJobModel,
    AssetProcessingWorkerModel,
    AssetWorkspaceMembershipModel,
)


def _format_datetime(value: datetime.datetime | None) -> str | None:
    return value.isoformat(timespec="seconds") if value else None


def _load_list(value: str | None) -> list[str]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(item) for item in parsed if str(item)]


class AssetProcessingSummaryRepository:
    """Read model for processing queue health and worker coverage."""

    def __init__(self, db):
        self.db = db

    def summarize_jobs(
        self,
        *,
        queued_status: str,
        running_status: str,
        completed_status: str,
        failed_status: str,
        workspace_id: str | None = None,
        offline_after_seconds: int,
        require_registered_workers: bool,
    ) -> Dict[str, Any]:
        now = datetime.datetime.utcnow()
        known_statuses = [
            queued_status,
            running_status,
            completed_status,
            failed_status,
        ]
        session = self.db.Session()
        try:
            status_counts = self._status_counts(
                session,
                known_statuses,
                workspace_id=workspace_id,
            )
            stale_running_count = self._stale_running_count(
                session,
                running_status=running_status,
                now=now,
                workspace_id=workspace_id,
            )
            oldest_queued_at = (
                self._scoped_job_query(session, workspace_id)
                .with_entities(func.min(AssetProcessingJobModel.created_at))
                .filter(AssetProcessingJobModel.status == queued_status)
                .scalar()
            )
            queued_groups = self._queued_operator_groups(
                session,
                queued_status=queued_status,
                workspace_id=workspace_id,
            )
            worker_rows = session.query(AssetProcessingWorkerModel).all()
            online_workers = self._online_workers(
                worker_rows,
                now=now,
                offline_after_seconds=offline_after_seconds,
            )
            coverage = self._coverage_summary(
                queued_groups,
                online_workers=online_workers,
            )
            return {
                "generated_at": _format_datetime(now),
                "workspace_id": workspace_id,
                "total_count": sum(status_counts.values()),
                "status_counts": status_counts,
                "queued_count": status_counts.get(queued_status, 0),
                "running_count": status_counts.get(running_status, 0),
                "completed_count": status_counts.get(completed_status, 0),
                "failed_count": status_counts.get(failed_status, 0),
                "stale_running_count": stale_running_count,
                "oldest_queued_age_seconds": self._age_seconds(
                    now,
                    oldest_queued_at,
                ),
                "registered_worker_count": len(worker_rows),
                "online_worker_count": len(online_workers),
                "offline_worker_count": len(worker_rows) - len(online_workers),
                "require_registered_workers": require_registered_workers,
                **coverage,
            }
        finally:
            self.db.Session.remove()

    @classmethod
    def _status_counts(
        cls,
        session,
        known_statuses: list[str],
        *,
        workspace_id: str | None,
    ) -> Dict[str, int]:
        status_counts = {status: 0 for status in known_statuses}
        rows = (
            cls._scoped_job_query(session, workspace_id)
            .with_entities(
                AssetProcessingJobModel.status,
                func.count(AssetProcessingJobModel.id),
            )
            .group_by(AssetProcessingJobModel.status)
            .all()
        )
        for status_value, count in rows:
            status_counts[str(status_value)] = int(count or 0)
        return status_counts

    @classmethod
    def _stale_running_count(
        cls,
        session,
        *,
        running_status: str,
        now: datetime.datetime,
        workspace_id: str | None,
    ) -> int:
        return int(
            cls._scoped_job_query(session, workspace_id)
            .with_entities(func.count(AssetProcessingJobModel.id))
            .filter(
                AssetProcessingJobModel.status == running_status,
                or_(
                    AssetProcessingJobModel.lease_expires_at.is_(None),
                    AssetProcessingJobModel.lease_expires_at <= now,
                ),
            )
            .scalar()
            or 0
        )

    @staticmethod
    def _queued_operator_groups(
        session,
        *,
        queued_status: str,
        workspace_id: str | None,
    ):
        query = session.query(
            AssetProcessingJobModel.operator_name,
            AssetModel.modality,
            func.count(AssetProcessingJobModel.id),
            func.min(AssetProcessingJobModel.created_at).label("oldest_at"),
        ).join(AssetModel, AssetModel.asset_id == AssetProcessingJobModel.asset_id)
        if workspace_id:
            query = query.join(
                AssetWorkspaceMembershipModel,
                AssetWorkspaceMembershipModel.asset_id
                == AssetProcessingJobModel.asset_id,
            ).filter(AssetWorkspaceMembershipModel.workspace_id == workspace_id)
        return (
            query.filter(AssetProcessingJobModel.status == queued_status)
            .group_by(AssetProcessingJobModel.operator_name, AssetModel.modality)
            .order_by(
                func.min(AssetProcessingJobModel.created_at).asc(),
                AssetProcessingJobModel.operator_name.asc(),
                AssetModel.modality.asc(),
            )
            .all()
        )

    @staticmethod
    def _scoped_job_query(session, workspace_id: str | None):
        query = session.query(AssetProcessingJobModel)
        if not workspace_id:
            return query
        return query.join(
            AssetWorkspaceMembershipModel,
            AssetWorkspaceMembershipModel.asset_id == AssetProcessingJobModel.asset_id,
        ).filter(AssetWorkspaceMembershipModel.workspace_id == workspace_id)

    @staticmethod
    def _online_workers(
        workers: list[AssetProcessingWorkerModel],
        *,
        now: datetime.datetime,
        offline_after_seconds: int,
    ) -> list[AssetProcessingWorkerModel]:
        online_cutoff = now - datetime.timedelta(seconds=offline_after_seconds)
        return [
            worker
            for worker in workers
            if worker.last_seen_at and worker.last_seen_at >= online_cutoff
        ]

    @classmethod
    def _coverage_summary(
        cls,
        queued_groups,
        *,
        online_workers: list[AssetProcessingWorkerModel],
    ) -> Dict[str, Any]:
        queued_operator_counts = []
        coverage_gaps = []
        covered_queued_count = 0
        uncovered_queued_count = 0
        for operator_name, modality, queued_count, _oldest_at in queued_groups:
            queued_item = {
                "operator_name": operator_name,
                "modality": modality,
                "queued_count": int(queued_count or 0),
            }
            queued_operator_counts.append(queued_item)
            online_worker_count = cls._count_matching_online_workers(
                online_workers,
                operator_name=operator_name,
                modality=modality,
            )
            if online_worker_count:
                covered_queued_count += queued_item["queued_count"]
                continue
            uncovered_queued_count += queued_item["queued_count"]
            coverage_gaps.append(
                {
                    **queued_item,
                    "online_worker_count": 0,
                }
            )
        return {
            "queued_operator_counts": queued_operator_counts,
            "covered_queued_count": covered_queued_count,
            "uncovered_queued_count": uncovered_queued_count,
            "coverage_gaps": coverage_gaps,
        }

    @staticmethod
    def _count_matching_online_workers(
        online_workers: list[AssetProcessingWorkerModel],
        *,
        operator_name: str,
        modality: str,
    ) -> int:
        count = 0
        for worker in online_workers:
            operators = _load_list(worker.operators_json)
            if operator_name not in operators:
                continue
            modalities = _load_list(worker.modalities_json)
            if modalities and modality not in modalities:
                continue
            count += 1
        return count

    @staticmethod
    def _age_seconds(
        now: datetime.datetime,
        started_at: datetime.datetime | None,
    ) -> int:
        if not started_at:
            return 0
        return max(0, int((now - started_at).total_seconds()))

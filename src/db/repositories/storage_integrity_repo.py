from __future__ import annotations

import datetime
import hashlib
import json
import uuid
from typing import Any, Dict, Iterable, Optional

from sqlalchemy import String, cast, exists, func, literal


ACTIVE_SCAN_STATUSES = ("queued", "running")
ISSUE_STORAGE_STATES = ("missing", "inaccessible")


class StorageIntegrityRepository:
    """Database boundary for storage scan jobs, checks, and cheap source metadata."""

    def __init__(self, db):
        self.db = db

    def create_scan(self, *, trigger: str, source_revision: str) -> Dict[str, Any]:
        from src.db.models import StorageIntegrityScanModel

        with self.db.session_scope() as session:
            active = (
                session.query(StorageIntegrityScanModel)
                .filter(StorageIntegrityScanModel.status.in_(ACTIVE_SCAN_STATUSES))
                .order_by(StorageIntegrityScanModel.created_at.desc())
                .first()
            )
            if active:
                payload = self._serialize_scan(active)
                payload["reused"] = True
                return payload

            row = StorageIntegrityScanModel(
                scan_id=f"integrity_{uuid.uuid4().hex}",
                trigger=str(trigger),
                source_revision=str(source_revision),
                status="queued",
                execution_mode="pending",
            )
            session.add(row)
            session.flush()
            payload = self._serialize_scan(row)
            payload["reused"] = False
            return payload

    def set_execution_mode(self, scan_id: str, execution_mode: str) -> None:
        from src.db.models import StorageIntegrityScanModel

        with self.db.session_scope() as session:
            row = session.get(StorageIntegrityScanModel, scan_id)
            if row:
                row.execution_mode = str(execution_mode)

    def mark_running(self, scan_id: str, *, total_count: int) -> Dict[str, Any]:
        from src.db.models import StorageIntegrityScanModel

        with self.db.session_scope() as session:
            row = session.get(StorageIntegrityScanModel, scan_id)
            if not row:
                raise KeyError(f"Storage integrity scan '{scan_id}' was not found.")
            row.status = "running"
            row.total_count = int(total_count)
            row.started_at = row.started_at or datetime.datetime.utcnow()
            row.error_message = None
            session.flush()
            return self._serialize_scan(row)

    def save_batch(
        self,
        scan_id: str,
        *,
        checks: Iterable[Dict[str, Any]],
        processed_count: int,
        counts: Dict[str, int],
        breakdown: Dict[str, Dict[str, int]],
        cursor: Dict[str, Any],
    ) -> None:
        from src.db.models import StorageIntegrityCheckModel, StorageIntegrityScanModel

        checked_at = datetime.datetime.utcnow()
        with self.db.session_scope() as session:
            scan = session.get(StorageIntegrityScanModel, scan_id)
            if not scan:
                raise KeyError(f"Storage integrity scan '{scan_id}' was not found.")

            for payload in checks:
                row = session.get(StorageIntegrityCheckModel, payload["asset_id"])
                if row is None:
                    row = StorageIntegrityCheckModel(asset_id=payload["asset_id"])
                    session.add(row)
                row.asset_kind = payload["asset_kind"]
                row.name = payload["name"]
                row.uri = payload["uri"]
                row.uri_hash = hashlib.sha256(
                    payload["uri"].encode("utf-8")
                ).hexdigest()
                row.storage_state = payload["storage_state"]
                row.quality_flags_json = json.dumps(
                    payload.get("quality_flags") or [],
                    ensure_ascii=False,
                    sort_keys=True,
                )
                row.scan_id = scan_id
                row.checked_at = checked_at

            self._apply_counts(scan, counts)
            scan.processed_count = int(processed_count)
            scan.breakdown_json = json.dumps(
                breakdown,
                ensure_ascii=False,
                sort_keys=True,
            )
            scan.cursor_json = json.dumps(
                cursor,
                ensure_ascii=False,
                sort_keys=True,
            )

    def complete_scan(
        self,
        scan_id: str,
        *,
        counts: Dict[str, int],
        breakdown: Dict[str, Dict[str, int]],
        processed_count: int,
    ) -> Dict[str, Any]:
        from src.db.models import StorageIntegrityScanModel

        with self.db.session_scope() as session:
            row = session.get(StorageIntegrityScanModel, scan_id)
            if not row:
                raise KeyError(f"Storage integrity scan '{scan_id}' was not found.")
            self._apply_counts(row, counts)
            row.processed_count = int(processed_count)
            row.breakdown_json = json.dumps(
                breakdown,
                ensure_ascii=False,
                sort_keys=True,
            )
            row.status = "completed"
            row.completed_at = datetime.datetime.utcnow()
            row.cursor_json = "{}"
            session.flush()
            return self._serialize_scan(row)

    def fail_scan(self, scan_id: str, error_message: str) -> Optional[Dict[str, Any]]:
        from src.db.models import StorageIntegrityScanModel

        with self.db.session_scope() as session:
            row = session.get(StorageIntegrityScanModel, scan_id)
            if not row:
                return None
            row.status = "failed"
            row.error_message = str(error_message)
            row.completed_at = datetime.datetime.utcnow()
            session.flush()
            return self._serialize_scan(row)

    def interrupt_stale_scans(
        self,
        *,
        cutoff: datetime.datetime,
    ) -> int:
        from src.db.models import StorageIntegrityScanModel

        with self.db.session_scope() as session:
            rows = (
                session.query(StorageIntegrityScanModel)
                .filter(
                    StorageIntegrityScanModel.status.in_(ACTIVE_SCAN_STATUSES),
                    StorageIntegrityScanModel.updated_at < cutoff,
                )
                .all()
            )
            for row in rows:
                row.status = "interrupted"
                row.error_message = "Scan heartbeat expired before completion."
                row.completed_at = datetime.datetime.utcnow()
            return len(rows)

    def get_active_scan(self) -> Optional[Dict[str, Any]]:
        from src.db.models import StorageIntegrityScanModel

        session = self.db.Session()
        try:
            row = (
                session.query(StorageIntegrityScanModel)
                .filter(StorageIntegrityScanModel.status.in_(ACTIVE_SCAN_STATUSES))
                .order_by(StorageIntegrityScanModel.created_at.desc())
                .first()
            )
            return self._serialize_scan(row) if row else None
        finally:
            self.db.Session.remove()

    def get_latest_scan(self) -> Optional[Dict[str, Any]]:
        from src.db.models import StorageIntegrityScanModel

        session = self.db.Session()
        try:
            row = (
                session.query(StorageIntegrityScanModel)
                .order_by(StorageIntegrityScanModel.created_at.desc())
                .first()
            )
            return self._serialize_scan(row) if row else None
        finally:
            self.db.Session.remove()

    def get_latest_completed_scan(self) -> Optional[Dict[str, Any]]:
        from src.db.models import StorageIntegrityScanModel

        session = self.db.Session()
        try:
            row = (
                session.query(StorageIntegrityScanModel)
                .filter_by(status="completed")
                .order_by(
                    StorageIntegrityScanModel.completed_at.desc(),
                    StorageIntegrityScanModel.created_at.desc(),
                )
                .first()
            )
            return self._serialize_scan(row) if row else None
        finally:
            self.db.Session.remove()

    def list_issues(
        self,
        *,
        scan_id: str,
        limit: int,
    ) -> Dict[str, Any]:
        from src.db.models import StorageIntegrityCheckModel

        session = self.db.Session()
        try:
            query = session.query(StorageIntegrityCheckModel).filter(
                StorageIntegrityCheckModel.scan_id == scan_id,
                StorageIntegrityCheckModel.storage_state.in_(ISSUE_STORAGE_STATES),
            )
            total = query.count()
            rows = (
                query.order_by(
                    StorageIntegrityCheckModel.storage_state.asc(),
                    StorageIntegrityCheckModel.asset_id.asc(),
                )
                .limit(int(limit))
                .all()
            )
            return {
                "items": [self._serialize_check(row) for row in rows],
                "total": int(total),
                "limit": int(limit),
            }
        finally:
            self.db.Session.remove()

    def count_sources(self, sources: Iterable[str]) -> int:
        from src.db.models import AssetModel, ImageModel, VideoTaskModel

        requested = {str(source).strip().lower() for source in sources}
        dedupe_synced_legacy = self._dedupe_synced_legacy_sources(requested)
        session = self.db.Session()
        try:
            total = 0
            if "generic" in requested:
                total += int(session.query(func.count()).select_from(AssetModel).scalar() or 0)
            if "image" in requested:
                image_query = session.query(ImageModel)
                if dedupe_synced_legacy:
                    image_query = self._without_synced_image_assets(
                        image_query,
                        AssetModel,
                        ImageModel,
                    )
                total += int(image_query.count() or 0)
            if "video" in requested:
                video_query = session.query(VideoTaskModel)
                if dedupe_synced_legacy:
                    video_query = self._without_synced_video_assets(
                        video_query,
                        AssetModel,
                        VideoTaskModel,
                    )
                total += int(video_query.count() or 0)
            return total
        finally:
            self.db.Session.remove()

    def list_source_refs(
        self,
        *,
        source: str,
        after: Any,
        limit: int,
    ) -> list[Dict[str, Any]]:
        from src.db.models import AssetModel, ImageModel, VideoTaskModel

        session = self.db.Session()
        try:
            if source == "generic":
                query = session.query(AssetModel)
                if after not in (None, ""):
                    query = query.filter(AssetModel.asset_id > str(after))
                rows = query.order_by(AssetModel.asset_id.asc()).limit(int(limit)).all()
                return [
                    {
                        "asset_id": row.asset_id,
                        "asset_kind": "generic",
                        "name": row.name,
                        "uri": row.uri,
                        "_cursor": row.asset_id,
                    }
                    for row in rows
                ]
            if source == "image":
                query = session.query(ImageModel)
                if self._dedupe_synced_legacy_sources(self._configured_sources()):
                    query = self._without_synced_image_assets(
                        query,
                        AssetModel,
                        ImageModel,
                    )
                if after not in (None, ""):
                    query = query.filter(ImageModel.id > int(after))
                rows = query.order_by(ImageModel.id.asc()).limit(int(limit)).all()
                return [
                    {
                        "asset_id": f"image:{row.id}",
                        "asset_kind": "image",
                        "name": row.filename,
                        "uri": row.local_path,
                        "_cursor": row.id,
                    }
                    for row in rows
                ]
            if source == "video":
                query = session.query(VideoTaskModel)
                if self._dedupe_synced_legacy_sources(self._configured_sources()):
                    query = self._without_synced_video_assets(
                        query,
                        AssetModel,
                        VideoTaskModel,
                    )
                if after not in (None, ""):
                    query = query.filter(VideoTaskModel.id > int(after))
                rows = query.order_by(VideoTaskModel.id.asc()).limit(int(limit)).all()
                return [
                    {
                        "asset_id": f"video:{row.task_id}",
                        "asset_kind": "video",
                        "name": row.task_id,
                        "uri": row.video_path,
                        "_cursor": row.id,
                    }
                    for row in rows
                ]
            raise ValueError(f"Unsupported storage integrity source: {source}")
        finally:
            self.db.Session.remove()

    def get_source_revision(self, sources: Iterable[str]) -> str:
        from src.db.models import AssetModel, ImageModel, VideoTaskModel

        requested = {str(source) for source in sources}
        session = self.db.Session()
        try:
            payload: Dict[str, Any] = {}
            if "generic" in requested:
                payload["generic"] = self._revision_tuple(
                    session.query(
                        func.count(AssetModel.asset_id),
                        func.max(AssetModel.updated_at),
                        func.max(AssetModel.asset_id),
                    ).one()
                )
            if "image" in requested:
                image_query = session.query(
                    func.count(ImageModel.id),
                    func.max(ImageModel.created_at),
                    func.max(ImageModel.id),
                )
                if self._dedupe_synced_legacy_sources(requested):
                    image_query = self._without_synced_image_assets(
                        image_query,
                        AssetModel,
                        ImageModel,
                    )
                payload["image"] = self._revision_tuple(
                    image_query.one()
                )
            if "video" in requested:
                video_query = session.query(
                    func.count(VideoTaskModel.id),
                    func.max(VideoTaskModel.updated_at),
                    func.max(VideoTaskModel.id),
                )
                if self._dedupe_synced_legacy_sources(requested):
                    video_query = self._without_synced_video_assets(
                        video_query,
                        AssetModel,
                        VideoTaskModel,
                    )
                payload["video"] = self._revision_tuple(
                    video_query.one()
                )
            serialized = json.dumps(payload, sort_keys=True, ensure_ascii=True)
            return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        finally:
            self.db.Session.remove()

    def summarize_legacy_assets(self) -> Dict[str, Any]:
        from src.db.models import ImageModel, VideoTaskModel

        session = self.db.Session()
        try:
            image_rows = (
                session.query(ImageModel.status, func.count(ImageModel.id))
                .group_by(ImageModel.status)
                .all()
            )
            video_rows = (
                session.query(VideoTaskModel.status, func.count(VideoTaskModel.id))
                .group_by(VideoTaskModel.status)
                .all()
            )
            return {
                "image_count": sum(int(count) for _status, count in image_rows),
                "video_count": sum(int(count) for _status, count in video_rows),
                "image_status_distribution": {
                    str(status): int(count) for status, count in image_rows
                },
                "video_status_distribution": {
                    str(status): int(count) for status, count in video_rows
                },
            }
        finally:
            self.db.Session.remove()

    def _apply_counts(self, row, counts: Dict[str, int]) -> None:
        row.available_count = int(counts.get("available", 0))
        row.missing_count = int(counts.get("missing", 0))
        row.external_count = int(counts.get("external", 0))
        row.unknown_count = int(counts.get("unknown", 0))
        row.inaccessible_count = int(counts.get("inaccessible", 0))

    def _revision_tuple(self, row) -> list[Any]:
        values = []
        for value in row:
            if isinstance(value, (datetime.datetime, datetime.date)):
                values.append(value.isoformat())
            else:
                values.append(value)
        return values

    def _configured_sources(self) -> set[str]:
        configured = self.db.config.get("storage.integrity.sources") or []
        return {str(source).strip().lower() for source in configured}

    def _dedupe_synced_legacy_sources(self, sources: Iterable[str]) -> bool:
        requested = {str(source).strip().lower() for source in sources}
        return bool(
            self.db.config.get("assets.legacy_sync.enabled", False)
            and "generic" in requested
        )

    def _without_synced_image_assets(self, query, asset_model, image_model):
        asset_id_expr = literal(
            self.db.config.get("assets.legacy_sync.image_asset_id_prefix", "image:")
        ) + cast(image_model.id, String)
        return query.filter(~exists().where(asset_model.asset_id == asset_id_expr))

    def _without_synced_video_assets(self, query, asset_model, video_model):
        asset_id_expr = literal(
            self.db.config.get("assets.legacy_sync.video_asset_id_prefix", "video:")
        ) + video_model.task_id
        return query.filter(~exists().where(asset_model.asset_id == asset_id_expr))

    def _serialize_scan(self, row) -> Dict[str, Any]:
        counts = {
            "available": int(row.available_count or 0),
            "missing": int(row.missing_count or 0),
            "external": int(row.external_count or 0),
            "unknown": int(row.unknown_count or 0),
            "inaccessible": int(row.inaccessible_count or 0),
        }
        return {
            "scan_id": row.scan_id,
            "trigger": row.trigger,
            "execution_mode": row.execution_mode,
            "status": row.status,
            "source_revision": row.source_revision,
            "cursor": self._load_json(row.cursor_json, {}),
            "breakdown": self._load_json(row.breakdown_json, {}),
            "total_count": int(row.total_count or 0),
            "processed_count": int(row.processed_count or 0),
            "counts": counts,
            "progress_percent": (
                100
                if row.status == "completed"
                else int(round((row.processed_count / row.total_count) * 100))
                if row.total_count
                else 0
            ),
            "error_message": row.error_message,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "started_at": row.started_at.isoformat() if row.started_at else None,
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    def _serialize_check(self, row) -> Dict[str, Any]:
        return {
            "asset_id": row.asset_id,
            "asset_kind": row.asset_kind,
            "name": row.name,
            "uri": row.uri,
            "storage_state": row.storage_state,
            "quality_flags": self._load_json(row.quality_flags_json, []),
            "scan_id": row.scan_id,
            "checked_at": row.checked_at.isoformat() if row.checked_at else None,
        }

    def _load_json(self, value: str, default: Any) -> Any:
        try:
            return json.loads(value) if value else default
        except (TypeError, json.JSONDecodeError):
            return default

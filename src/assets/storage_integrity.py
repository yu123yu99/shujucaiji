from __future__ import annotations

import datetime
import logging
from typing import Any, Dict, Iterable, Optional

from src.assets.storage_quality import evaluate_storage_quality, resolve_data_quality_status


logger = logging.getLogger(__name__)
STORAGE_STATES = ("available", "missing", "external", "unknown", "inaccessible")


class StorageIntegrityService:
    """Run bounded storage scans and expose persisted snapshot freshness."""

    def __init__(self, config, db):
        self.config = config
        self.db = db

    def start_scan(self, *, trigger: str) -> Dict[str, Any]:
        self.recover_interrupted_scans()
        return self.db.create_storage_integrity_scan(
            trigger=trigger,
            source_revision=self.current_source_revision(),
        )

    def run_scan(self, scan_id: str) -> Dict[str, Any]:
        sources = self._sources()
        batch_size = self._positive_int("storage.integrity.batch_size")
        total_count = self.db.count_storage_integrity_sources(sources)
        self.db.mark_storage_integrity_scan_running(
            scan_id,
            total_count=total_count,
        )

        counts = self._empty_counts()
        breakdown = {source: self._empty_counts() for source in sources}
        processed_count = 0

        try:
            for source in sources:
                cursor = None
                while True:
                    refs = self.db.list_storage_integrity_source_refs(
                        source=source,
                        after=cursor,
                        limit=batch_size,
                    )
                    if not refs:
                        break

                    checks = [self._inspect_ref(ref) for ref in refs]
                    for check in checks:
                        state = check["storage_state"]
                        counts[state] += 1
                        breakdown[source][state] += 1
                    processed_count += len(checks)
                    cursor = refs[-1]["_cursor"]
                    self.db.save_storage_integrity_batch(
                        scan_id,
                        checks=checks,
                        processed_count=processed_count,
                        counts=counts,
                        breakdown=breakdown,
                        cursor={"source": source, "after": cursor},
                    )

            return self.db.complete_storage_integrity_scan(
                scan_id,
                counts=counts,
                breakdown=breakdown,
                processed_count=processed_count,
            )
        except Exception as exc:
            logger.exception("Storage integrity scan %s failed.", scan_id)
            self.db.fail_storage_integrity_scan(scan_id, str(exc))
            raise

    def get_status(self, *, include_legacy: bool = True) -> Dict[str, Any]:
        self.recover_interrupted_scans()
        active = self.db.get_active_storage_integrity_scan()
        latest = self.db.get_latest_storage_integrity_scan()
        completed = self.db.get_latest_completed_storage_integrity_scan()
        revision = self.current_source_revision()
        stale, stale_reasons = self._snapshot_staleness(completed, revision)
        snapshot = self._build_snapshot(
            completed,
            include_legacy=include_legacy,
            stale=stale,
            stale_reasons=stale_reasons,
        )
        return {
            "snapshot": snapshot,
            "active_scan": active,
            "latest_scan": active or latest,
            "refresh_scheduled": False,
        }

    def list_issues(self, *, limit: Optional[int] = None) -> Dict[str, Any]:
        completed = self.db.get_latest_completed_storage_integrity_scan()
        resolved_limit = (
            self._positive_int("storage.integrity.issue_limit")
            if limit is None
            else int(limit)
        )
        max_limit = self._positive_int("storage.integrity.issue_limit")
        if resolved_limit <= 0 or resolved_limit > max_limit:
            raise ValueError(
                f"Storage integrity issue limit must be between 1 and {max_limit}."
            )
        if not completed:
            return {
                "items": [],
                "total": 0,
                "limit": resolved_limit,
                "scan_id": None,
            }
        payload = self.db.list_storage_integrity_issues(
            scan_id=completed["scan_id"],
            limit=resolved_limit,
        )
        payload["scan_id"] = completed["scan_id"]
        return payload

    def recover_interrupted_scans(self) -> int:
        max_run_seconds = self._positive_float("storage.integrity.max_run_seconds")
        cutoff = datetime.datetime.utcnow() - datetime.timedelta(
            seconds=max_run_seconds
        )
        return self.db.interrupt_stale_storage_integrity_scans(cutoff=cutoff)

    def current_source_revision(self) -> str:
        return self.db.get_storage_integrity_source_revision(self._sources())

    def _inspect_ref(self, ref: Dict[str, Any]) -> Dict[str, Any]:
        try:
            quality = evaluate_storage_quality(ref.get("uri"))
        except OSError:
            quality = {
                "storage_state": "inaccessible",
                "quality_flags": ["storage_inaccessible"],
            }
        state = str(quality.get("storage_state") or "unknown")
        if state not in STORAGE_STATES:
            state = "unknown"
        return {
            "asset_id": str(ref["asset_id"]),
            "asset_kind": str(ref["asset_kind"]),
            "name": str(ref.get("name") or ref["asset_id"]),
            "uri": str(ref.get("uri") or ""),
            "storage_state": state,
            "quality_flags": list(quality.get("quality_flags") or []),
        }

    def _build_snapshot(
        self,
        completed: Optional[Dict[str, Any]],
        *,
        include_legacy: bool,
        stale: bool,
        stale_reasons: list[str],
    ) -> Dict[str, Any]:
        if not completed:
            return {
                "scan_id": None,
                "status": "not_scanned",
                "stale": True,
                "stale_reasons": stale_reasons,
                "checked_at": None,
                "total_count": 0,
                "processed_count": 0,
                "storage_state_distribution": {},
                "missing_file_count": 0,
                "inaccessible_file_count": 0,
                "file_backed_asset_count": 0,
                "data_quality_status": "unknown",
            }

        counts = dict(completed.get("counts") or {})
        processed_count = int(completed.get("processed_count") or 0)
        total_count = int(completed.get("total_count") or 0)
        if not include_legacy:
            counts = self._normalized_counts(
                (completed.get("breakdown") or {}).get("generic") or {}
            )
            total_count = sum(counts.values())
            processed_count = total_count

        distribution = {
            state: int(count)
            for state, count in counts.items()
            if int(count or 0) > 0
        }
        missing_count = int(counts.get("missing") or 0)
        inaccessible_count = int(counts.get("inaccessible") or 0)
        issue_count = missing_count + inaccessible_count
        file_backed_count = (
            int(counts.get("available") or 0)
            + missing_count
            + inaccessible_count
        )
        quality_status = resolve_data_quality_status(
            total_count=total_count,
            missing_file_count=issue_count,
        )
        if stale:
            quality_status = "unknown"

        return {
            "scan_id": completed.get("scan_id"),
            "status": completed.get("status"),
            "stale": bool(stale),
            "stale_reasons": list(stale_reasons),
            "checked_at": completed.get("completed_at"),
            "total_count": total_count,
            "processed_count": processed_count,
            "storage_state_distribution": dict(sorted(distribution.items())),
            "missing_file_count": missing_count,
            "inaccessible_file_count": inaccessible_count,
            "file_backed_asset_count": file_backed_count,
            "data_quality_status": quality_status,
        }

    def _snapshot_staleness(
        self,
        completed: Optional[Dict[str, Any]],
        current_revision: str,
    ) -> tuple[bool, list[str]]:
        if not completed:
            return True, ["not_scanned"]

        reasons = []
        if completed.get("source_revision") != current_revision:
            reasons.append("source_changed")

        completed_at = self._parse_datetime(completed.get("completed_at"))
        if completed_at is None:
            reasons.append("missing_completion_time")
        else:
            ttl_seconds = self._positive_float(
                "storage.integrity.snapshot_ttl_seconds"
            )
            age_seconds = (
                datetime.datetime.utcnow() - completed_at
            ).total_seconds()
            if age_seconds > ttl_seconds:
                reasons.append("ttl_expired")
        return bool(reasons), reasons

    def _sources(self) -> tuple[str, ...]:
        configured = self.config.get("storage.integrity.sources")
        if not isinstance(configured, (list, tuple)) or not configured:
            raise RuntimeError(
                "Missing required configuration: storage.integrity.sources"
            )
        sources = tuple(str(source).strip().lower() for source in configured)
        invalid = [source for source in sources if source not in {"generic", "image", "video"}]
        if invalid:
            raise RuntimeError(
                "Unsupported storage integrity sources: " + ", ".join(invalid)
            )
        return sources

    def _empty_counts(self) -> Dict[str, int]:
        return {state: 0 for state in STORAGE_STATES}

    def _normalized_counts(self, counts: Dict[str, Any]) -> Dict[str, int]:
        return {state: int(counts.get(state) or 0) for state in STORAGE_STATES}

    def _positive_int(self, key: str) -> int:
        value = self.config.get(key)
        if value is None or int(value) <= 0:
            raise RuntimeError(f"Configuration '{key}' must be a positive integer.")
        return int(value)

    def _positive_float(self, key: str) -> float:
        value = self.config.get(key)
        if value is None or float(value) <= 0:
            raise RuntimeError(f"Configuration '{key}' must be positive.")
        return float(value)

    def _parse_datetime(self, value: Any) -> Optional[datetime.datetime]:
        if isinstance(value, datetime.datetime):
            return value.replace(tzinfo=None)
        if not value:
            return None
        try:
            parsed = datetime.datetime.fromisoformat(str(value))
        except ValueError:
            return None
        return parsed.replace(tzinfo=None)


class StorageIntegrityCoordinator:
    """Choose Celery or local background execution and coordinate refreshes."""

    def __init__(self, config, db):
        self.config = config
        self.db = db
        self.service = StorageIntegrityService(config, db)

    def start_manual(self, background_tasks) -> Dict[str, Any]:
        scan = self.service.start_scan(trigger="manual")
        return self._dispatch_if_new(scan, background_tasks)

    def ensure_fresh(self, background_tasks) -> Dict[str, Any]:
        status = self.service.get_status()
        snapshot = status["snapshot"]
        auto_refresh = bool(self.config.get("storage.integrity.auto_refresh"))
        auto_refresh_on_empty = bool(
            self.config.get("storage.integrity.auto_refresh_on_empty")
        )
        should_refresh = (
            auto_refresh
            and snapshot.get("stale")
            and (
                snapshot.get("scan_id") is not None
                or auto_refresh_on_empty
            )
        )
        if not should_refresh:
            return status

        scan = self.service.start_scan(trigger="auto")
        dispatched = self._dispatch_if_new(scan, background_tasks)
        status["active_scan"] = dispatched
        status["latest_scan"] = dispatched
        status["refresh_scheduled"] = not bool(dispatched.get("reused"))
        return status

    def _dispatch_if_new(self, scan: Dict[str, Any], background_tasks) -> Dict[str, Any]:
        if scan.get("reused"):
            return scan

        if bool(self.config.get("storage.integrity.prefer_celery")):
            try:
                from src.runtime.celery_app import celery_app

                if celery_app is not None:
                    celery_app.send_task(
                        "tasks.run_storage_integrity_scan",
                        args=[scan["scan_id"]],
                    )
                    self.db.set_storage_integrity_execution_mode(
                        scan["scan_id"],
                        "celery",
                    )
                    scan["execution_mode"] = "celery"
                    return scan
            except Exception:
                logger.exception(
                    "Celery storage integrity dispatch failed; using local background task."
                )

        self.db.set_storage_integrity_execution_mode(scan["scan_id"], "background")
        scan["execution_mode"] = "background"
        background_tasks.add_task(
            run_storage_integrity_scan,
            self.config,
            self.db,
            scan["scan_id"],
        )
        return scan


def run_storage_integrity_scan(config, db, scan_id: str) -> Dict[str, Any]:
    return StorageIntegrityService(config, db).run_scan(scan_id)

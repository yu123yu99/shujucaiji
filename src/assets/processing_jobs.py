from __future__ import annotations

import json
from copy import deepcopy
from typing import Any, Dict, Optional

from src.assets.catalog import (
    AssetCatalogService,
    AssetConflictError,
    AssetNotFoundError,
    AssetValidationError,
)
from src.assets.operator_registry import ProcessingOperatorRegistry
from src.assets.processing_workers import ProcessingWorkerDirectoryService


class AssetProcessingJobService:
    """Coordinate persistent processing jobs without executing arbitrary code."""

    def __init__(self, config: Any, db: Any):
        self.config = config
        self.db = db
        self.catalog = AssetCatalogService(config, db)
        self.operator_registry = ProcessingOperatorRegistry(config)
        self.worker_directory = ProcessingWorkerDirectoryService(config, db)

    def create_job(
        self,
        asset_id: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        if self._is_legacy_asset_id(asset_id):
            raise AssetConflictError(
                "Legacy assets cannot enter the generic processing job queue."
            )
        asset = self.catalog.get_asset(asset_id)
        operation = payload.get("operation") or {}
        resolved_operation = self.operator_registry.resolve_operation(
            modality=asset.get("modality"),
            operation=operation,
        )
        operator_name = resolved_operation["name"]
        operator_version = resolved_operation["version"]
        parameters = self._limited_mapping(
            resolved_operation["parameters"],
            "Processing parameters",
        )
        priority = self._bounded_priority(payload.get("priority"))
        max_attempts = self._bounded_max_attempts(payload.get("max_attempts"))
        processing_status = self._status("processing_asset_status")
        self._ensure_source_can_process(asset.get("status"), processing_status)

        result = self.db.create_asset_processing_job(
            asset_id=asset_id,
            operator_name=operator_name,
            operator_version=operator_version,
            parameters=parameters,
            priority=priority,
            max_attempts=max_attempts,
            queued_status=self._status("queued_status"),
            running_status=self._status("running_status"),
            processing_asset_status=processing_status,
            message="Processing job queued.",
        )
        if result.get("error") == "asset_not_found":
            raise AssetNotFoundError(f"Asset '{asset_id}' was not found.")
        if result.get("error") == "active_job":
            active_job = result.get("job") or {}
            raise AssetConflictError(
                f"Asset already has active processing job "
                f"'{active_job.get('job_id') or 'unknown'}'."
            )
        return result["job"]

    def create_jobs(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        limit = self._batch_create_limit()
        asset_ids = self._batch_asset_ids(payload, limit=limit)
        jobs: list[Dict[str, Any]] = []
        skipped: list[Dict[str, str]] = []
        errors: list[Dict[str, str]] = []
        for asset_id in asset_ids:
            try:
                jobs.append(self.create_job(asset_id, payload))
            except AssetConflictError as exc:
                skipped.append({"asset_id": asset_id, "reason": str(exc)})
            except (AssetNotFoundError, AssetValidationError) as exc:
                errors.append({"asset_id": asset_id, "reason": str(exc)})

        return {
            "status": self._batch_create_status(
                created_count=len(jobs),
                skipped_count=len(skipped),
                error_count=len(errors),
            ),
            "requested_count": len(asset_ids),
            "created_count": len(jobs),
            "skipped_count": len(skipped),
            "error_count": len(errors),
            "limit": limit,
            "created": jobs,
            "skipped": skipped,
            "errors": errors,
            "message": self._batch_create_message(
                created_count=len(jobs),
                skipped_count=len(skipped),
                error_count=len(errors),
            ),
        }

    def claim_next(
        self,
        *,
        worker_id: Any,
        operator_name: Any = None,
        lease_seconds: Any = None,
    ) -> Dict[str, Any]:
        normalized_worker = self._required_text(worker_id, "worker_id")
        normalized_operator = self._optional_text(operator_name)
        resolved_lease_seconds = self._bounded_lease_seconds(lease_seconds)
        self.worker_directory.ensure_worker_can_claim(
            worker_id=normalized_worker,
            operator_name=normalized_operator,
        )
        job = self.db.claim_next_asset_processing_job(
            worker_id=normalized_worker,
            operator_name=normalized_operator,
            queued_status=self._status("queued_status"),
            running_status=self._status("running_status"),
            failed_status=self._status("failed_status"),
            processing_asset_status=self._status("processing_asset_status"),
            lease_seconds=resolved_lease_seconds,
        )
        if not job:
            raise AssetNotFoundError("No queued asset processing job is available.")
        self.worker_directory.mark_active(
            worker_id=normalized_worker,
            active_job_id=job.get("job_id"),
        )
        return job

    def heartbeat_job(
        self,
        job_id: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        worker_id = self._required_text(payload.get("worker_id"), "worker_id")
        lease_seconds = self._bounded_lease_seconds(payload.get("lease_seconds"))
        result = self.db.heartbeat_asset_processing_job(
            job_id=job_id,
            worker_id=worker_id,
            lease_seconds=lease_seconds,
            running_status=self._status("running_status"),
        )
        self._raise_finish_error(result, job_id, None)
        return result["job"]

    def complete_job(
        self,
        job_id: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        worker_id = self._required_text(payload.get("worker_id"), "worker_id")
        output_asset_id = self._required_text(
            payload.get("output_asset_id"),
            "output_asset_id",
        )
        output = self.catalog.get_asset(output_asset_id)
        metrics = self._limited_mapping(
            payload.get("metrics") or {},
            "Processing metrics",
        )
        result = self.db.complete_asset_processing_job(
            job_id=job_id,
            worker_id=worker_id,
            output_asset_id=output_asset_id,
            metrics=metrics,
            running_status=self._status("running_status"),
            completed_status=self._status("completed_status"),
            processing_asset_status=self._status("processing_asset_status"),
            message="Processing job completed.",
        )
        self._raise_finish_error(result, job_id, output)
        self.worker_directory.mark_active(worker_id=worker_id, active_job_id=None)
        return result["job"]

    def fail_job(
        self,
        job_id: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        worker_id = self._required_text(payload.get("worker_id"), "worker_id")
        message = self._required_text(payload.get("message"), "failure message")
        error_details = self._limited_mapping(
            payload.get("details") or {},
            "Processing error details",
        )
        result = self.db.fail_asset_processing_job(
            job_id=job_id,
            worker_id=worker_id,
            message=message,
            error_details=error_details,
            running_status=self._status("running_status"),
            failed_status=self._status("failed_status"),
            processing_asset_status=self._status("processing_asset_status"),
        )
        self._raise_finish_error(result, job_id, None)
        self.worker_directory.mark_active(worker_id=worker_id, active_job_id=None)
        return result["job"]

    def retry_job(self, job_id: str) -> Dict[str, Any]:
        job = self.get_job(job_id)
        failed_status = self._status("failed_status")
        if job.get("status") != failed_status:
            raise AssetConflictError(
                "Only failed processing jobs can be manually retried."
            )
        asset = self.catalog.get_asset(job["asset_id"])
        processing_status = self._status("processing_asset_status")
        self._ensure_source_can_process(asset.get("status"), processing_status)
        result = self.db.retry_asset_processing_job(
            job_id=job_id,
            failed_status=failed_status,
            queued_status=self._status("queued_status"),
            running_status=self._status("running_status"),
            processing_asset_status=processing_status,
            message="Failed processing job manually requeued.",
        )
        error = result.get("error")
        if error == "job_not_found":
            raise AssetNotFoundError(
                f"Asset processing job '{job_id}' was not found."
            )
        if error == "asset_not_found":
            raise AssetNotFoundError(f"Asset '{job['asset_id']}' was not found.")
        messages = {
            "invalid_status": "Only failed processing jobs can be manually retried.",
            "active_job": "Asset already has another active processing job.",
            "source_status_changed": (
                "Asset status changed after the failure; retry was not queued."
            ),
        }
        if error:
            raise AssetConflictError(
                messages.get(error, "Processing job retry conflicted.")
            )
        return result["job"]

    def get_job(self, job_id: str) -> Dict[str, Any]:
        job = self.db.get_asset_processing_job(job_id)
        if not job:
            raise AssetNotFoundError(
                f"Asset processing job '{job_id}' was not found."
            )
        return job

    def recover_expired_jobs(self) -> Dict[str, Any]:
        limit = int(
            self._required_config("assets.processing_jobs.recovery_batch_limit")
        )
        if limit <= 0:
            raise RuntimeError(
                "assets.processing_jobs.recovery_batch_limit must be positive."
            )
        result = self.db.recover_expired_asset_processing_jobs(
            queued_status=self._status("queued_status"),
            running_status=self._status("running_status"),
            failed_status=self._status("failed_status"),
            processing_asset_status=self._status("processing_asset_status"),
            limit=limit,
        )
        return {"status": "completed", **result}

    def list_jobs(
        self,
        *,
        asset_id: Optional[str] = None,
        status: Optional[str] = None,
        workspace_id: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        if asset_id:
            self.catalog.get_asset(asset_id)
        normalized_workspace = self._workspace_id(workspace_id)
        normalized_status = self._optional_text(status)
        if normalized_status and normalized_status not in self._job_statuses():
            raise AssetValidationError(
                f"Unsupported asset processing job status '{normalized_status}'."
            )
        resolved_limit = self._list_limit(limit)
        items = self.db.list_asset_processing_jobs(
            asset_id=asset_id,
            status=normalized_status,
            workspace_id=normalized_workspace,
            limit=resolved_limit,
        )
        return {
            "items": items,
            "count": len(items),
            "limit": resolved_limit,
            "workspace_id": normalized_workspace,
        }

    def get_summary(self, *, workspace_id: Optional[str] = None) -> Dict[str, Any]:
        normalized_workspace = self._workspace_id(workspace_id)
        return self.db.summarize_asset_processing_jobs(
            queued_status=self._status("queued_status"),
            running_status=self._status("running_status"),
            completed_status=self._status("completed_status"),
            failed_status=self._status("failed_status"),
            workspace_id=normalized_workspace,
            offline_after_seconds=int(
                self._required_config(
                    "assets.processing_workers.offline_after_seconds"
                )
            ),
            require_registered_workers=bool(
                self._required_config(
                    "assets.processing_workers.require_registered_workers"
                )
            ),
        )

    def list_events(
        self,
        job_id: str,
        *,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        self.get_job(job_id)
        resolved_limit = self._event_list_limit(limit)
        items = self.db.list_asset_processing_job_events(
            job_id=job_id,
            limit=resolved_limit,
        )
        return {
            "items": items,
            "count": len(items),
            "limit": resolved_limit,
        }

    def _raise_finish_error(
        self,
        result: Dict[str, Any],
        job_id: str,
        output: Optional[Dict[str, Any]],
    ) -> None:
        error = result.get("error")
        if not error:
            return
        if error == "job_not_found":
            raise AssetNotFoundError(
                f"Asset processing job '{job_id}' was not found."
            )
        if error == "output_not_found":
            output_id = (output or {}).get("asset_id") or "unknown"
            raise AssetNotFoundError(f"Output asset '{output_id}' was not found.")
        messages = {
            "worker_mismatch": "Processing job is owned by another worker.",
            "invalid_status": "Processing job is not in the running state.",
            "lease_expired": (
                "Processing job lease has expired and must be claimed again."
            ),
            "output_lineage_mismatch": (
                "Output asset is not a direct derivation of the processing source."
            ),
        }
        raise AssetConflictError(messages.get(error, "Processing job update conflicted."))

    def _ensure_source_can_process(
        self,
        current_status: Any,
        processing_status: str,
    ) -> None:
        current = str(current_status or "").strip().lower()
        if current == processing_status:
            return
        transitions = self._required_config("assets.status_transitions")
        allowed = {
            str(item).strip().lower()
            for item in (transitions or {}).get(current, [])
        }
        if processing_status not in allowed:
            raise AssetConflictError(
                f"Asset status '{current}' cannot enter processing."
            )

    def _limited_mapping(self, value: Any, label: str) -> Dict[str, Any]:
        if not isinstance(value, dict):
            raise AssetValidationError(f"{label} must be a JSON object.")
        try:
            serialized = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as exc:
            raise AssetValidationError(f"{label} must be JSON serializable.") from exc
        max_bytes = int(
            self._required_config("assets.max_processing_payload_bytes")
        )
        if len(serialized.encode("utf-8")) > max_bytes:
            raise AssetValidationError(f"{label} exceeds the configured size limit.")
        return deepcopy(value)

    def _bounded_priority(self, value: Any) -> int:
        if value is None:
            value = self._required_config("assets.processing_jobs.default_priority")
        priority = int(value)
        minimum = int(self._required_config("assets.processing_jobs.min_priority"))
        maximum = int(self._required_config("assets.processing_jobs.max_priority"))
        if priority < minimum or priority > maximum:
            raise AssetValidationError(
                f"Processing priority must be between {minimum} and {maximum}."
            )
        return priority

    def _bounded_max_attempts(self, value: Any) -> int:
        if value is None:
            value = self._required_config(
                "assets.processing_jobs.default_max_attempts"
            )
        attempts = int(value)
        minimum = int(
            self._required_config("assets.processing_jobs.min_max_attempts")
        )
        maximum = int(
            self._required_config("assets.processing_jobs.max_max_attempts")
        )
        if attempts < minimum or attempts > maximum:
            raise AssetValidationError(
                f"Processing max attempts must be between {minimum} and {maximum}."
            )
        return attempts

    def _bounded_lease_seconds(self, value: Any) -> int:
        if value is None:
            value = self._required_config(
                "assets.processing_jobs.default_lease_seconds"
            )
        lease_seconds = int(value)
        minimum = int(
            self._required_config("assets.processing_jobs.min_lease_seconds")
        )
        maximum = int(
            self._required_config("assets.processing_jobs.max_lease_seconds")
        )
        if lease_seconds < minimum or lease_seconds > maximum:
            raise AssetValidationError(
                f"Processing lease must be between {minimum} and {maximum} seconds."
            )
        return lease_seconds

    def _list_limit(self, value: Optional[int]) -> int:
        default_limit = int(
            self._required_config("assets.processing_jobs.default_list_limit")
        )
        max_limit = int(
            self._required_config("assets.processing_jobs.max_list_limit")
        )
        resolved = default_limit if value is None else int(value)
        if resolved <= 0 or resolved > max_limit:
            raise AssetValidationError(
                f"Processing job list limit must be between 1 and {max_limit}."
            )
        return resolved

    def _batch_create_limit(self) -> int:
        limit = int(self._required_config("assets.processing_jobs.batch_create_limit"))
        if limit <= 0:
            raise RuntimeError(
                "assets.processing_jobs.batch_create_limit must be positive."
            )
        return limit

    def _batch_asset_ids(self, payload: Dict[str, Any], *, limit: int) -> list[str]:
        asset_ids = self._text_list(payload.get("asset_ids") or [])
        if not asset_ids:
            workspace_id = self._optional_text(payload.get("workspace_id"))
            if not workspace_id:
                raise AssetValidationError(
                    "asset_ids or workspace_id is required for batch job creation."
                )
            assets = self.catalog.list_assets(
                modality=self._optional_text(payload.get("modality")),
                status=self._optional_text(payload.get("status")),
                include_legacy=False,
                limit=limit,
                workspace_id=workspace_id,
            )
            asset_ids = [
                str(item.get("asset_id") or "").strip()
                for item in assets.get("items") or []
                if str(item.get("asset_id") or "").strip()
            ]
        if not asset_ids:
            raise AssetValidationError("No assets matched the batch job request.")
        if len(asset_ids) > limit:
            raise AssetValidationError(
                f"asset_ids exceeds assets.processing_jobs.batch_create_limit ({limit})."
            )
        return asset_ids

    @staticmethod
    def _text_list(value: Any) -> list[str]:
        if not isinstance(value, list):
            raise AssetValidationError("asset_ids must be a list.")
        return list(dict.fromkeys(
            str(item).strip()
            for item in value
            if str(item).strip()
        ))

    @staticmethod
    def _batch_create_status(
        *,
        created_count: int,
        skipped_count: int,
        error_count: int,
    ) -> str:
        if error_count:
            return "partial" if created_count or skipped_count else "failed"
        if created_count or skipped_count:
            return "completed"
        return "idle"

    @staticmethod
    def _batch_create_message(
        *,
        created_count: int,
        skipped_count: int,
        error_count: int,
    ) -> str:
        return (
            f"Created {created_count} processing job(s), "
            f"skipped {skipped_count}, errors {error_count}."
        )

    def _event_list_limit(self, value: Optional[int]) -> int:
        default_limit = int(
            self._required_config(
                "assets.processing_job_events.default_list_limit"
            )
        )
        max_limit = int(
            self._required_config("assets.processing_job_events.max_list_limit")
        )
        resolved = default_limit if value is None else int(value)
        if resolved <= 0 or resolved > max_limit:
            raise AssetValidationError(
                f"Processing job event list limit must be between 1 and {max_limit}."
            )
        return resolved

    def _job_statuses(self) -> set[str]:
        return {
            self._status("queued_status"),
            self._status("running_status"),
            self._status("completed_status"),
            self._status("failed_status"),
        }

    def _status(self, key: str) -> str:
        return str(
            self._required_config(f"assets.processing_jobs.{key}")
        ).strip().lower()

    def _required_config(self, key: str) -> Any:
        value = self.config.get(key)
        if value is None:
            raise RuntimeError(f"Missing required configuration: {key}")
        return value

    def _required_text(self, value: Any, label: str) -> str:
        text = str(value or "").strip()
        if not text:
            raise AssetValidationError(f"{label} is required.")
        return text

    def _optional_text(self, value: Any) -> Optional[str]:
        text = str(value).strip() if value is not None else ""
        return text or None

    def _workspace_id(self, workspace_id: Optional[str]) -> Optional[str]:
        normalized = self._optional_text(workspace_id)
        if normalized and not self.db.get_asset_workspace(normalized):
            raise AssetNotFoundError(f"Workspace '{normalized}' was not found.")
        return normalized

    def _is_legacy_asset_id(self, asset_id: str) -> bool:
        if not (asset_id.startswith("image:") or asset_id.startswith("video:")):
            return False
        if not hasattr(self.db, "get_asset"):
            return True
        return self.db.get_asset(asset_id) is None

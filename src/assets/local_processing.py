from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from src.assets.catalog import (
    AssetCatalogService,
    AssetConflictError,
    AssetNotFoundError,
    AssetValidationError,
)
from src.assets.local_executors import LocalExecutorRegistry
from src.assets.operator_registry import ProcessingOperatorRegistry
from src.assets.processing_jobs import AssetProcessingJobService
from src.assets.processing_workers import ProcessingWorkerDirectoryService


class LocalProcessingExecutorService:
    """Execute config-bound processing jobs inside the platform process."""

    def __init__(self, config: Any, db: Any):
        self.config = config
        self.db = db
        self.catalog = AssetCatalogService(config, db)
        self.job_service = AssetProcessingJobService(config, db)
        self.operator_registry = ProcessingOperatorRegistry(config)
        self.worker_directory = ProcessingWorkerDirectoryService(config, db)
        self.executor_registry = LocalExecutorRegistry()

    def execute_next(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure_enabled()
        worker_id = self._worker_id(payload.get("worker_id"))
        lease_seconds = payload.get("lease_seconds")
        operator_names = self._target_operator_names(payload.get("operator_name"))
        self._register_worker(worker_id=worker_id, operator_names=operator_names)

        result = self._execute_next_registered_job(
            worker_id=worker_id,
            lease_seconds=lease_seconds,
            operator_names=operator_names,
        )
        if result:
            return result

        return {
            "status": "idle",
            "job": None,
            "output_asset": None,
            "message": "No queued local processing job is available.",
        }

    def execute_queued(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure_enabled()
        worker_id = self._worker_id(payload.get("worker_id"))
        lease_seconds = payload.get("lease_seconds")
        operator_names = self._target_operator_names(payload.get("operator_name"))
        limit = self._batch_limit(payload.get("limit"))
        self._register_worker(worker_id=worker_id, operator_names=operator_names)

        items: list[Dict[str, Any]] = []
        for _index in range(limit):
            result = self._execute_next_registered_job(
                worker_id=worker_id,
                lease_seconds=lease_seconds,
                operator_names=operator_names,
            )
            if not result:
                break
            items.append(result)

        completed_status = self._required_text(
            self._required_config("assets.processing_jobs.completed_status"),
            "completed processing job status",
        )
        failed_status = self._required_text(
            self._required_config("assets.processing_jobs.failed_status"),
            "failed processing job status",
        )
        completed_count = sum(
            1 for item in items if item.get("status") == completed_status
        )
        failed_count = sum(
            1 for item in items if item.get("status") == failed_status
        )
        return {
            "status": self._batch_status(
                processed_count=len(items),
                completed_count=completed_count,
                failed_count=failed_count,
                completed_status=completed_status,
                failed_status=failed_status,
            ),
            "limit": limit,
            "processed_count": len(items),
            "completed_count": completed_count,
            "failed_count": failed_count,
            "items": items,
            "message": self._batch_message(
                processed_count=len(items),
                completed_count=completed_count,
                failed_count=failed_count,
            ),
        }

    def _execute_next_registered_job(
        self,
        *,
        worker_id: str,
        lease_seconds: Any,
        operator_names: list[str],
    ) -> Optional[Dict[str, Any]]:
        for operator_name in operator_names:
            try:
                job = self.job_service.claim_next(
                    worker_id=worker_id,
                    operator_name=operator_name,
                    lease_seconds=lease_seconds,
                )
            except AssetNotFoundError:
                continue
            return self._execute_claimed_job(
                job,
                worker_id=worker_id,
            )
        return None

    def _execute_claimed_job(
        self,
        job: Dict[str, Any],
        *,
        worker_id: str,
    ) -> Dict[str, Any]:
        try:
            asset = self.catalog.get_asset(job["asset_id"])
            binding = self._binding_for(job["operator_name"])
            executor = self.executor_registry.create(binding["kind"])
            output = executor.execute(
                asset=asset,
                job=job,
                binding=binding,
                output_dir=self._output_dir(),
            )
            output_asset = self.catalog.register_derivation(
                asset["asset_id"],
                {
                    "name": output.name,
                    "uri": output.uri,
                    "modality": output.modality,
                    "mime_type": output.mime_type,
                    "checksum": output.checksum,
                    "size_bytes": output.size_bytes,
                    "metadata": output.metadata,
                    "operation": {
                        "name": job["operator_name"],
                        "version": job.get("operator_version"),
                        "parameters": job.get("parameters") or {},
                        "metrics": output.metrics,
                    },
                },
            )
            completed = self.job_service.complete_job(
                job["job_id"],
                {
                    "worker_id": worker_id,
                    "output_asset_id": output_asset["asset_id"],
                    "metrics": output.metrics,
                },
            )
            return {
                "status": completed["status"],
                "job": completed,
                "output_asset": output_asset,
                "message": completed.get("message") or "",
            }
        except Exception as exc:
            failed = self.job_service.fail_job(
                job["job_id"],
                {
                    "worker_id": worker_id,
                    "message": str(exc) or exc.__class__.__name__,
                    "details": {
                        "exception_type": exc.__class__.__name__,
                        "operator_name": job.get("operator_name"),
                    },
                },
            )
            return {
                "status": failed["status"],
                "job": failed,
                "output_asset": None,
                "message": failed.get("message") or str(exc),
            }

    def _register_worker(self, *, worker_id: str, operator_names: list[str]) -> None:
        operators = self.operator_registry.list_operators().get("items") or []
        operator_set = set(operator_names)
        modalities: list[str] = []
        for operator in operators:
            if operator.get("name") not in operator_set:
                continue
            modalities.extend(operator.get("input_modalities") or [])
        self.worker_directory.register_worker({
            "worker_id": worker_id,
            "display_name": self._required_config(
                "assets.local_processing.display_name"
            ),
            "operators": operator_names,
            "modalities": list(dict.fromkeys(modalities)),
            "metadata": {
                "kind": "local_processing",
                "operator_count": len(operator_names),
            },
        })

    def _target_operator_names(self, operator_name: Any) -> list[str]:
        bindings = self._operator_bindings()
        requested = self._optional_text(operator_name)
        if requested:
            if requested not in bindings:
                raise AssetValidationError(
                    f"Processing operator '{requested}' has no local executor binding."
                )
            return [requested]
        names = [name for name in bindings.keys() if str(name).strip()]
        if not names:
            raise AssetValidationError(
                "No local processing executor bindings are configured."
            )
        return names

    def _binding_for(self, operator_name: str) -> Dict[str, Any]:
        binding = self._operator_bindings().get(operator_name)
        if not isinstance(binding, dict):
            raise AssetValidationError(
                f"Processing operator '{operator_name}' has no local executor binding."
            )
        kind = self._required_text(binding.get("kind"), "local executor kind")
        return {**binding, "kind": kind}

    def _operator_bindings(self) -> Dict[str, Any]:
        bindings = self._required_config(
            "assets.local_processing.operator_bindings"
        )
        if not isinstance(bindings, dict):
            raise RuntimeError(
                "assets.local_processing.operator_bindings must be an object."
            )
        return bindings

    def _output_dir(self) -> Path:
        output_dir = Path(
            self._required_text(
                self._required_config("assets.local_processing.output_dir"),
                "local processing output_dir",
            )
        ).resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir

    def _worker_id(self, value: Any) -> str:
        return self._optional_text(value) or self._required_text(
            self._required_config("assets.local_processing.worker_id"),
            "local processing worker_id",
        )

    def _batch_limit(self, value: Any) -> int:
        maximum = self._positive_int(
            self._required_config("assets.local_processing.max_batch_limit"),
            "max_batch_limit",
        )
        default = self._positive_int(
            self._required_config("assets.local_processing.default_batch_limit"),
            "default_batch_limit",
        )
        if default > maximum:
            raise RuntimeError(
                "assets.local_processing.default_batch_limit cannot exceed "
                "assets.local_processing.max_batch_limit."
            )
        requested = default if value is None else self._positive_int(value, "limit")
        if requested > maximum:
            raise AssetValidationError(
                f"limit must be less than or equal to max_batch_limit ({maximum})."
            )
        return requested

    @staticmethod
    def _batch_status(
        *,
        processed_count: int,
        completed_count: int,
        failed_count: int,
        completed_status: str,
        failed_status: str,
    ) -> str:
        if processed_count == 0:
            return "idle"
        if failed_count == processed_count:
            return failed_status
        if completed_count == processed_count:
            return completed_status
        return "partial"

    @staticmethod
    def _batch_message(
        *,
        processed_count: int,
        completed_count: int,
        failed_count: int,
    ) -> str:
        if processed_count == 0:
            return "No queued local processing job is available."
        return (
            f"Processed {processed_count} local processing job(s): "
            f"{completed_count} completed, {failed_count} failed."
        )

    def _ensure_enabled(self) -> None:
        if not bool(self._required_config("assets.local_processing.enabled")):
            raise AssetConflictError("Local processing execution is disabled.")

    def _required_config(self, key: str) -> Any:
        value = self.config.get(key)
        if value is None:
            raise RuntimeError(f"Missing required configuration: {key}")
        return value

    @staticmethod
    def _positive_int(value: Any, label: str) -> int:
        resolved = int(value)
        if resolved <= 0:
            raise AssetValidationError(f"{label} must be positive.")
        return resolved

    @staticmethod
    def _required_text(value: Any, label: str) -> str:
        text = str(value or "").strip()
        if not text:
            raise AssetValidationError(f"{label} is required.")
        return text

    @staticmethod
    def _optional_text(value: Any) -> Optional[str]:
        text = str(value).strip() if value is not None else ""
        return text or None

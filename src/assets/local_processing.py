from __future__ import annotations

import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any, Dict, Optional

from src.assets.catalog import (
    AssetCatalogService,
    AssetConflictError,
    AssetNotFoundError,
    AssetValidationError,
)
from src.assets.local_executors import LocalExecutorRegistry
from src.assets.local_executors.contracts import LocalProcessingOutput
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
            "output_assets": [],
            "message": "No queued local processing job is available.",
        }

    def execute_queued(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self._ensure_enabled()
        worker_id = self._worker_id(payload.get("worker_id"))
        lease_seconds = payload.get("lease_seconds")
        operator_names = self._target_operator_names(payload.get("operator_name"))
        limit = self._batch_limit(payload.get("limit"))
        concurrency = self._batch_concurrency(payload.get("concurrency"))
        time_budget_seconds = self._batch_run_seconds()
        started_at = time.monotonic()
        worker_ids = self._worker_ids(worker_id, concurrency)
        for slot_worker_id in worker_ids:
            self._register_worker(
                worker_id=slot_worker_id,
                operator_names=operator_names,
            )

        if concurrency == 1:
            items, stop_reason = self._execute_queued_serial(
                worker_id=worker_ids[0],
                lease_seconds=lease_seconds,
                operator_names=operator_names,
                limit=limit,
                started_at=started_at,
                time_budget_seconds=time_budget_seconds,
            )
        else:
            items, stop_reason = self._execute_queued_concurrent(
                worker_ids=worker_ids,
                lease_seconds=lease_seconds,
                operator_names=operator_names,
                limit=limit,
                started_at=started_at,
                time_budget_seconds=time_budget_seconds,
            )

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
        elapsed_seconds = round(time.monotonic() - started_at, 3)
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
            "stop_reason": stop_reason,
            "concurrency": concurrency,
            "time_budget_seconds": time_budget_seconds,
            "elapsed_seconds": elapsed_seconds,
            "items": items,
            "message": self._batch_message(
                processed_count=len(items),
                completed_count=completed_count,
                failed_count=failed_count,
                stop_reason=stop_reason,
            ),
        }

    def _execute_queued_serial(
        self,
        *,
        worker_id: str,
        lease_seconds: Any,
        operator_names: list[str],
        limit: int,
        started_at: float,
        time_budget_seconds: float,
    ) -> tuple[list[Dict[str, Any]], str]:
        stop_reason = "limit_reached"
        items: list[Dict[str, Any]] = []
        for _index in range(limit):
            result = self._execute_next_registered_job(
                worker_id=worker_id,
                lease_seconds=lease_seconds,
                operator_names=operator_names,
            )
            if not result:
                stop_reason = "queue_empty"
                break
            items.append(result)
            if time.monotonic() - started_at >= time_budget_seconds:
                stop_reason = "time_budget_exhausted"
                break
        return items, stop_reason

    def _execute_queued_concurrent(
        self,
        *,
        worker_ids: list[str],
        lease_seconds: Any,
        operator_names: list[str],
        limit: int,
        started_at: float,
        time_budget_seconds: float,
    ) -> tuple[list[Dict[str, Any]], str]:
        stop_reason = "limit_reached"
        stop_scheduling = False
        scheduled_count = 0
        items: list[Dict[str, Any]] = []

        with ThreadPoolExecutor(max_workers=len(worker_ids)) as executor:
            futures = {}

            def schedule(worker_id: str) -> None:
                nonlocal scheduled_count
                if scheduled_count >= limit:
                    return
                future = executor.submit(
                    self._execute_next_registered_job,
                    worker_id=worker_id,
                    lease_seconds=lease_seconds,
                    operator_names=operator_names,
                )
                futures[future] = worker_id
                scheduled_count += 1

            for worker_id in worker_ids:
                schedule(worker_id)

            while futures:
                completed, _pending = wait(
                    futures,
                    return_when=FIRST_COMPLETED,
                )
                for future in completed:
                    slot_worker_id = futures.pop(future)
                    result = future.result()
                    if result:
                        items.append(result)
                    else:
                        stop_reason = "queue_empty"
                        stop_scheduling = True

                    budget_exhausted = (
                        time.monotonic() - started_at >= time_budget_seconds
                    )
                    if budget_exhausted and scheduled_count < limit:
                        stop_reason = "time_budget_exhausted"
                        stop_scheduling = True

                    if (
                        not stop_scheduling
                        and scheduled_count < limit
                        and not budget_exhausted
                    ):
                        schedule(slot_worker_id)

        if not items and stop_reason == "limit_reached":
            stop_reason = "queue_empty"
        return items, stop_reason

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
            raw_output = executor.execute(
                asset=asset,
                job=job,
                binding=binding,
                output_dir=self._output_dir(),
            )
            outputs = self._normalize_outputs(raw_output)
            output_assets = self._register_output_assets(
                source_asset=asset,
                job=job,
                outputs=outputs,
            )
            output_asset = output_assets[0]
            metrics = self._job_metrics(outputs=outputs, output_assets=output_assets)
            completed = self.job_service.complete_job(
                job["job_id"],
                {
                    "worker_id": worker_id,
                    "output_asset_id": output_asset["asset_id"],
                    "metrics": metrics,
                },
            )
            return {
                "status": completed["status"],
                "job": completed,
                "output_asset": output_asset,
                "output_assets": output_assets,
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
                "output_assets": [],
                "message": failed.get("message") or str(exc),
            }

    def _normalize_outputs(self, output: Any) -> list[LocalProcessingOutput]:
        outputs = output if isinstance(output, list) else [output]
        if not outputs:
            raise AssetValidationError(
                "Local processing executor did not produce any output assets."
            )
        for item in outputs:
            if not isinstance(item, LocalProcessingOutput):
                raise AssetValidationError(
                    "Local processing executor returned an invalid output payload."
                )
        return outputs

    def _register_output_assets(
        self,
        *,
        source_asset: Dict[str, Any],
        job: Dict[str, Any],
        outputs: list[LocalProcessingOutput],
    ) -> list[Dict[str, Any]]:
        output_assets: list[Dict[str, Any]] = []
        for output in outputs:
            output_assets.append(
                self.catalog.register_derivation(
                    source_asset["asset_id"],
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
            )
        return output_assets

    @staticmethod
    def _job_metrics(
        *,
        outputs: list[LocalProcessingOutput],
        output_assets: list[Dict[str, Any]],
    ) -> Dict[str, Any]:
        if len(outputs) == 1:
            return dict(outputs[0].metrics)
        metrics = dict(outputs[0].metrics)
        metrics["output_asset_count"] = len(output_assets)
        metrics["output_asset_ids"] = [
            str(asset.get("asset_id"))
            for asset in output_assets
            if str(asset.get("asset_id") or "").strip()
        ]
        return metrics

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

    def _batch_concurrency(self, value: Any) -> int:
        maximum = self._positive_int(
            self._required_config("assets.local_processing.max_concurrency"),
            "max_concurrency",
        )
        default = self._positive_int(
            self._required_config("assets.local_processing.default_concurrency"),
            "default_concurrency",
        )
        if default > maximum:
            raise RuntimeError(
                "assets.local_processing.default_concurrency cannot exceed "
                "assets.local_processing.max_concurrency."
            )
        requested = (
            default
            if value is None
            else self._positive_int(value, "concurrency")
        )
        if requested > maximum:
            raise AssetValidationError(
                f"concurrency must be less than or equal to max_concurrency ({maximum})."
            )
        return requested

    def _worker_ids(self, worker_id: str, concurrency: int) -> list[str]:
        if concurrency == 1:
            return [worker_id]
        template = self._required_text(
            self._required_config(
                "assets.local_processing.concurrent_worker_id_template"
            ),
            "concurrent worker_id template",
        )
        worker_ids: list[str] = []
        for slot in range(1, concurrency + 1):
            try:
                slot_worker_id = template.format(worker_id=worker_id, slot=slot)
            except (IndexError, KeyError, ValueError) as exc:
                raise RuntimeError(
                    "assets.local_processing.concurrent_worker_id_template must "
                    "support {worker_id} and {slot}."
                ) from exc
            worker_ids.append(
                self._required_text(slot_worker_id, "concurrent worker_id")
            )
        if len(set(worker_ids)) != len(worker_ids):
            raise RuntimeError(
                "assets.local_processing.concurrent_worker_id_template must "
                "produce unique worker ids."
            )
        return worker_ids

    def _batch_run_seconds(self) -> float:
        return self._positive_float(
            self._required_config("assets.local_processing.max_batch_run_seconds"),
            "max_batch_run_seconds",
        )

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
        stop_reason: str,
    ) -> str:
        if processed_count == 0:
            return "No queued local processing job is available."
        message = (
            f"Processed {processed_count} local processing job(s): "
            f"{completed_count} completed, {failed_count} failed."
        )
        if stop_reason == "time_budget_exhausted":
            return f"{message} Stopped at the configured local batch time budget."
        return message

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
    def _positive_float(value: Any, label: str) -> float:
        resolved = float(value)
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

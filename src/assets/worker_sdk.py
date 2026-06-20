from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

import httpx


class WorkerProtocolError(RuntimeError):
    """Raised when the platform rejects or cannot complete a worker operation."""


@dataclass(frozen=True)
class ProcessingResult:
    name: str
    uri: str
    modality: str
    mime_type: Optional[str] = None
    checksum: Optional[str] = None
    size_bytes: Optional[int] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    metrics: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class WorkerRunResult:
    status: str
    job_id: str
    output_asset_id: Optional[str] = None
    message: str = ""


class ProcessingWorkerClient:
    """Client-side protocol helper for externally hosted processing workers."""

    def __init__(
        self,
        *,
        base_url: str,
        worker_id: str,
        operator_name: Optional[str],
        operators: Optional[list[str]] = None,
        modalities: Optional[list[str]] = None,
        display_name: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        lease_seconds: int,
        heartbeat_interval_seconds: float,
        request_timeout_seconds: float,
        api_key: Optional[str] = None,
        client: Optional[httpx.Client] = None,
    ):
        self.base_url = self._required_text(base_url, "base_url").rstrip("/")
        self.worker_id = self._required_text(worker_id, "worker_id")
        self.operator_name = self._optional_text(operator_name)
        self.operators = self._text_list(
            operators or ([self.operator_name] if self.operator_name else []),
            "operators",
            require_non_empty=True,
        )
        self.modalities = self._text_list(modalities or [], "modalities")
        self.display_name = self._optional_text(display_name)
        self.metadata = dict(metadata or {})
        self.lease_seconds = self._positive_int(lease_seconds, "lease_seconds")
        self.heartbeat_interval_seconds = self._positive_float(
            heartbeat_interval_seconds,
            "heartbeat_interval_seconds",
        )
        self.request_timeout_seconds = self._positive_float(
            request_timeout_seconds,
            "request_timeout_seconds",
        )
        self.api_key = self._optional_text(api_key)
        self._owns_client = client is None
        self.client = client or httpx.Client()

    @classmethod
    def from_env(
        cls,
        *,
        client: Optional[httpx.Client] = None,
    ) -> "ProcessingWorkerClient":
        return cls(
            base_url=cls._required_env("SHUJUCAIJI_API_BASE_URL"),
            worker_id=cls._required_env("SHUJUCAIJI_WORKER_ID"),
            operator_name=os.getenv("SHUJUCAIJI_OPERATOR_NAME"),
            operators=cls._split_env_list(
                os.getenv("SHUJUCAIJI_WORKER_OPERATORS")
                or os.getenv("SHUJUCAIJI_OPERATOR_NAME")
                or ""
            ),
            modalities=cls._split_env_list(os.getenv("SHUJUCAIJI_WORKER_MODALITIES") or ""),
            display_name=os.getenv("SHUJUCAIJI_WORKER_DISPLAY_NAME"),
            lease_seconds=cls._required_env(
                "SHUJUCAIJI_WORKER_LEASE_SECONDS"
            ),
            heartbeat_interval_seconds=cls._required_env(
                "SHUJUCAIJI_WORKER_HEARTBEAT_SECONDS"
            ),
            request_timeout_seconds=cls._required_env(
                "SHUJUCAIJI_WORKER_TIMEOUT_SECONDS"
            ),
            api_key=os.getenv("SHUJUCAIJI_API_KEY"),
            metadata={},
            client=client,
        )

    def list_operators(
        self,
        *,
        modality: Optional[str] = None,
    ) -> Dict[str, Any]:
        params = {"modality": modality} if modality else None
        return self._request_json(
            "GET",
            "/assets/processing-operators",
            params=params,
        )

    def claim(self) -> Optional[Dict[str, Any]]:
        self.register_worker()
        response = self._request(
            "POST",
            "/assets/processing-jobs/claim",
            json={
                "worker_id": self.worker_id,
                "operator_name": self.operator_name,
                "lease_seconds": self.lease_seconds,
            },
        )
        if response.status_code == 404:
            return None
        return self._read_response(response)

    def register_worker(self) -> Dict[str, Any]:
        return self._request_json(
            "POST",
            "/assets/processing-workers/register",
            json={
                "worker_id": self.worker_id,
                "display_name": self.display_name,
                "operators": self.operators,
                "modalities": self.modalities,
                "metadata": self.metadata,
            },
        )

    def worker_heartbeat(self, *, active_job_id: Optional[str] = None) -> Dict[str, Any]:
        return self._request_json(
            "POST",
            f"/assets/processing-workers/{self.worker_id}/heartbeat",
            json={
                "active_job_id": active_job_id,
                "metadata": self.metadata,
            },
        )

    def run_once(
        self,
        handler: Callable[[Dict[str, Any]], ProcessingResult],
    ) -> Optional[WorkerRunResult]:
        job = self.claim()
        if not job:
            return None

        heartbeat = _LeaseHeartbeat(
            client=self,
            job_id=job["job_id"],
            interval_seconds=self.heartbeat_interval_seconds,
        )
        heartbeat.start()
        try:
            result = handler(job)
            if not isinstance(result, ProcessingResult):
                raise TypeError("Processing handler must return ProcessingResult.")
        except Exception as exc:
            heartbeat.stop()
            self._fail_job(job["job_id"], exc)
            return WorkerRunResult(
                status="failed",
                job_id=job["job_id"],
                message=str(exc),
            )

        heartbeat.stop()
        heartbeat.raise_if_failed()
        output = self._register_derivation(job, result)
        completed = self._request_json(
            "POST",
            f"/assets/processing-jobs/{job['job_id']}/complete",
            json={
                "worker_id": self.worker_id,
                "output_asset_id": output["asset_id"],
                "metrics": result.metrics,
            },
        )
        return WorkerRunResult(
            status=str(completed.get("status") or "completed"),
            job_id=job["job_id"],
            output_asset_id=output["asset_id"],
            message=str(completed.get("message") or ""),
        )

    def heartbeat(self, job_id: str) -> Dict[str, Any]:
        return self._request_json(
            "POST",
            f"/assets/processing-jobs/{job_id}/heartbeat",
            json={
                "worker_id": self.worker_id,
                "lease_seconds": self.lease_seconds,
            },
        )

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def _register_derivation(
        self,
        job: Dict[str, Any],
        result: ProcessingResult,
    ) -> Dict[str, Any]:
        return self._request_json(
            "POST",
            f"/assets/{job['asset_id']}/derivations",
            json={
                "name": result.name,
                "uri": result.uri,
                "modality": result.modality,
                "mime_type": result.mime_type,
                "checksum": result.checksum,
                "size_bytes": result.size_bytes,
                "metadata": result.metadata,
                "operation": {
                    "name": job["operator_name"],
                    "version": job.get("operator_version"),
                    "parameters": job.get("parameters") or {},
                    "metrics": result.metrics,
                },
            },
        )

    def _fail_job(self, job_id: str, exc: Exception) -> Dict[str, Any]:
        return self._request_json(
            "POST",
            f"/assets/processing-jobs/{job_id}/fail",
            json={
                "worker_id": self.worker_id,
                "message": str(exc) or exc.__class__.__name__,
                "details": {
                    "exception_type": exc.__class__.__name__,
                    "retryable": False,
                },
            },
        )

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        json: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self._read_response(
            self._request(method, path, json=json, params=params)
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
    ) -> httpx.Response:
        headers = {"X-API-Key": self.api_key} if self.api_key else None
        try:
            return self.client.request(
                method,
                f"{self.base_url}{path}",
                json=json,
                params=params,
                headers=headers,
                timeout=self.request_timeout_seconds,
            )
        except httpx.HTTPError as exc:
            raise WorkerProtocolError(
                f"Worker request failed for {method} {path}: {exc}"
            ) from exc

    @staticmethod
    def _read_response(response: httpx.Response) -> Dict[str, Any]:
        if response.is_success:
            payload = response.json()
            if not isinstance(payload, dict):
                raise WorkerProtocolError("Platform response must be a JSON object.")
            return payload
        try:
            payload = response.json()
            detail = payload.get("detail") if isinstance(payload, dict) else None
        except ValueError:
            detail = None
        raise WorkerProtocolError(
            str(detail or f"Platform request failed with HTTP {response.status_code}.")
        )

    @staticmethod
    def _required_text(value: Any, label: str) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValueError(f"{label} is required.")
        return text

    @staticmethod
    def _optional_text(value: Any) -> Optional[str]:
        text = str(value).strip() if value is not None else ""
        return text or None

    @staticmethod
    def _positive_int(value: Any, label: str) -> int:
        resolved = int(value)
        if resolved <= 0:
            raise ValueError(f"{label} must be positive.")
        return resolved

    @staticmethod
    def _positive_float(value: Any, label: str) -> float:
        resolved = float(value)
        if resolved <= 0:
            raise ValueError(f"{label} must be positive.")
        return resolved

    @staticmethod
    def _text_list(
        value: list[str],
        label: str,
        *,
        require_non_empty: bool = False,
    ) -> list[str]:
        if not isinstance(value, list):
            raise ValueError(f"{label} must be a list.")
        normalized = [
            str(item).strip()
            for item in value
            if str(item).strip()
        ]
        if require_non_empty and not normalized:
            raise ValueError(f"{label} must contain at least one value.")
        return list(dict.fromkeys(normalized))

    @staticmethod
    def _split_env_list(value: str) -> list[str]:
        return [
            item.strip()
            for item in str(value or "").split(",")
            if item.strip()
        ]

    @staticmethod
    def _required_env(name: str) -> str:
        value = os.getenv(name)
        if value is None or not value.strip():
            raise ValueError(f"Environment variable {name} is required.")
        return value


class _LeaseHeartbeat:
    def __init__(
        self,
        *,
        client: ProcessingWorkerClient,
        job_id: str,
        interval_seconds: float,
    ):
        self.client = client
        self.job_id = job_id
        self.interval_seconds = interval_seconds
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._error: Optional[Exception] = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=self.interval_seconds + 1)

    def raise_if_failed(self) -> None:
        if self._error:
            raise WorkerProtocolError(
                f"Processing lease heartbeat failed: {self._error}"
            ) from self._error

    def _run(self) -> None:
        while not self._stop_event.wait(self.interval_seconds):
            try:
                self.client.heartbeat(self.job_id)
                self.client.worker_heartbeat(active_job_id=self.job_id)
            except Exception as exc:
                self._error = exc
                self._stop_event.set()
                return

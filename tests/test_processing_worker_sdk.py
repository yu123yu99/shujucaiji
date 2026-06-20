import importlib
import json
import threading
import time

import httpx


def test_worker_sdk_claims_heartbeats_registers_output_and_completes():
    worker_sdk = importlib.import_module("src.assets.worker_sdk")
    calls = []
    calls_lock = threading.Lock()

    def transport_handler(request: httpx.Request) -> httpx.Response:
        with calls_lock:
            calls.append(
                {
                    "path": request.url.path,
                    "headers": dict(request.headers),
                    "json": (
                        json.loads(request.content.decode("utf-8"))
                        if request.content
                        else None
                    ),
                }
            )
        if request.url.path.endswith("/processing-workers/register"):
            return httpx.Response(200, json={"status": "online"})
        if request.url.path.endswith("/processing-workers/audio-worker-1/heartbeat"):
            return httpx.Response(200, json={"status": "online"})
        if request.url.path.endswith("/processing-jobs/claim"):
            return httpx.Response(
                200,
                json={
                    "job_id": "process_123",
                    "asset_id": "asset_source",
                    "operator_name": "denoise_audio",
                    "operator_version": "2.1",
                    "parameters": {"strength": 0.25},
                },
            )
        if request.url.path.endswith("/heartbeat"):
            return httpx.Response(200, json={"status": "running"})
        if request.url.path.endswith("/derivations"):
            return httpx.Response(201, json={"asset_id": "asset_output"})
        if request.url.path.endswith("/complete"):
            return httpx.Response(200, json={"status": "completed"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    client = httpx.Client(transport=httpx.MockTransport(transport_handler))
    worker = worker_sdk.ProcessingWorkerClient(
        base_url="http://platform.local/api",
        worker_id="audio-worker-1",
        operator_name="denoise_audio",
        operators=["denoise_audio"],
        modalities=["audio"],
        lease_seconds=30,
        heartbeat_interval_seconds=0.01,
        request_timeout_seconds=5,
        api_key="worker-secret",
        client=client,
    )

    def process(job):
        assert job["asset_id"] == "asset_source"
        time.sleep(0.04)
        return worker_sdk.ProcessingResult(
            name="denoised.wav",
            uri="s3://processed/denoised.wav",
            modality="audio",
            mime_type="audio/wav",
            metadata={"channels": 1},
            metrics={"snr_gain": 3.5},
        )

    result = worker.run_once(process)

    assert result.status == "completed"
    assert result.job_id == "process_123"
    assert result.output_asset_id == "asset_output"
    paths = [call["path"] for call in calls]
    assert paths[0].endswith("/processing-workers/register")
    assert paths[1].endswith("/processing-jobs/claim")
    assert any(path.endswith("/heartbeat") for path in paths)
    assert any(path.endswith("/processing-workers/audio-worker-1/heartbeat") for path in paths)
    assert any(path.endswith("/assets/asset_source/derivations") for path in paths)
    assert paths[-1].endswith("/processing-jobs/process_123/complete")
    assert all(
        call["headers"].get("x-api-key") == "worker-secret"
        for call in calls
    )

    derivation_call = next(
        call for call in calls if call["path"].endswith("/derivations")
    )
    assert derivation_call["json"]["operation"] == {
        "name": "denoise_audio",
        "version": "2.1",
        "parameters": {"strength": 0.25},
        "metrics": {"snr_gain": 3.5},
    }


def test_worker_sdk_reports_handler_failure_and_treats_empty_queue_as_idle():
    worker_sdk = importlib.import_module("src.assets.worker_sdk")
    claim_count = 0
    failure_payload = {}

    def transport_handler(request: httpx.Request) -> httpx.Response:
        nonlocal claim_count
        if request.url.path.endswith("/processing-workers/register"):
            return httpx.Response(200, json={"status": "online"})
        if request.url.path.endswith("/processing-jobs/claim"):
            claim_count += 1
            if claim_count == 1:
                return httpx.Response(
                    200,
                    json={
                        "job_id": "process_failed",
                        "asset_id": "asset_source",
                        "operator_name": "extract_text",
                        "operator_version": "1.0",
                        "parameters": {"language": "zh"},
                    },
                )
            return httpx.Response(404, json={"detail": "No queued job."})
        if request.url.path.endswith("/fail"):
            failure_payload.update(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"status": "failed"})
        if request.url.path.endswith("/heartbeat"):
            return httpx.Response(200, json={"status": "running"})
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    client = httpx.Client(transport=httpx.MockTransport(transport_handler))
    worker = worker_sdk.ProcessingWorkerClient(
        base_url="http://platform.local/api",
        worker_id="document-worker-1",
        operator_name="extract_text",
        operators=["extract_text"],
        modalities=["document"],
        lease_seconds=30,
        heartbeat_interval_seconds=5,
        request_timeout_seconds=5,
        client=client,
    )

    def explode(_job):
        raise ValueError("document is encrypted")

    failed = worker.run_once(explode)
    idle = worker.run_once(explode)

    assert failed.status == "failed"
    assert idle is None
    assert failure_payload["worker_id"] == "document-worker-1"
    assert failure_payload["message"] == "document is encrypted"
    assert failure_payload["details"] == {
        "exception_type": "ValueError",
        "retryable": False,
    }


def test_worker_sdk_can_be_configured_entirely_from_environment(monkeypatch):
    worker_sdk = importlib.import_module("src.assets.worker_sdk")
    monkeypatch.setenv("SHUJUCAIJI_API_BASE_URL", "http://platform.local/api")
    monkeypatch.setenv("SHUJUCAIJI_WORKER_ID", "env-worker")
    monkeypatch.setenv("SHUJUCAIJI_OPERATOR_NAME", "normalize_table")
    monkeypatch.setenv("SHUJUCAIJI_WORKER_LEASE_SECONDS", "90")
    monkeypatch.setenv("SHUJUCAIJI_WORKER_HEARTBEAT_SECONDS", "20")
    monkeypatch.setenv("SHUJUCAIJI_WORKER_TIMEOUT_SECONDS", "8")
    monkeypatch.setenv("SHUJUCAIJI_API_KEY", "env-secret")

    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(404, json={"detail": "idle"})
        )
    )
    worker = worker_sdk.ProcessingWorkerClient.from_env(client=client)

    assert worker.base_url == "http://platform.local/api"
    assert worker.worker_id == "env-worker"
    assert worker.operator_name == "normalize_table"
    assert worker.operators == ["normalize_table"]
    assert worker.lease_seconds == 90
    assert worker.heartbeat_interval_seconds == 20
    assert worker.request_timeout_seconds == 8
    assert worker.api_key == "env-secret"

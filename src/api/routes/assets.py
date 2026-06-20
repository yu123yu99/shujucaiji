from typing import Any, Dict, Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from src.api.dependencies import get_config, get_db
from src.assets.catalog import (
    AssetCatalogService,
    AssetConflictError,
    AssetNotFoundError,
    AssetValidationError,
)
from src.assets.dataset_snapshot import AssetDatasetSnapshotService
from src.assets.storage_integrity import (
    StorageIntegrityCoordinator,
    StorageIntegrityService,
)
from src.assets.processing_jobs import AssetProcessingJobService
from src.assets.local_processing import LocalProcessingExecutorService
from src.assets.operator_registry import ProcessingOperatorRegistry
from src.assets.processing_workers import ProcessingWorkerDirectoryService
from src.assets.workspaces import AssetWorkspaceService


router = APIRouter(prefix="/assets", tags=["assets"])


class AssetCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    uri: str = Field(min_length=1)
    modality: str = Field(min_length=1, max_length=32)
    mime_type: Optional[str] = Field(default=None, max_length=255)
    status: Optional[str] = Field(default=None, max_length=32)
    source_type: Optional[str] = Field(default=None, max_length=64)
    source_ref: Optional[str] = Field(default=None, max_length=255)
    parent_asset_id: Optional[str] = Field(default=None, max_length=64)
    workspace_id: Optional[str] = Field(default=None, max_length=64)
    checksum: Optional[str] = Field(default=None, max_length=128)
    size_bytes: Optional[int] = Field(default=None, ge=0)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AssetWorkspaceCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: Optional[str] = None
    status: Optional[str] = Field(default=None, max_length=32)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AssetAnnotationCreateRequest(BaseModel):
    annotation_type: str = Field(min_length=1, max_length=64)
    label: Optional[str] = Field(default=None, max_length=255)
    payload: Dict[str, Any] = Field(default_factory=dict)
    source: str = Field(default="human", min_length=1, max_length=32)
    confidence: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class AssetAnnotationBatchItemRequest(BaseModel):
    asset_id: str = Field(min_length=1, max_length=64)
    annotation: AssetAnnotationCreateRequest


class AssetAnnotationBatchCreateRequest(BaseModel):
    items: list[AssetAnnotationBatchItemRequest] = Field(min_length=1)


class AssetStatusUpdateRequest(BaseModel):
    status: str = Field(min_length=1, max_length=32)


class AssetProcessingOperationRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    version: Optional[str] = Field(default=None, max_length=64)
    parameters: Dict[str, Any] = Field(default_factory=dict)
    metrics: Dict[str, Any] = Field(default_factory=dict)


class AssetDerivationCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    uri: str = Field(min_length=1)
    modality: str = Field(min_length=1, max_length=32)
    mime_type: Optional[str] = Field(default=None, max_length=255)
    checksum: Optional[str] = Field(default=None, max_length=128)
    size_bytes: Optional[int] = Field(default=None, ge=0)
    metadata: Dict[str, Any] = Field(default_factory=dict)
    operation: AssetProcessingOperationRequest


class AssetProcessingJobCreateRequest(BaseModel):
    operation: AssetProcessingOperationRequest
    priority: Optional[int] = None
    max_attempts: Optional[int] = None


class AssetProcessingJobBatchCreateRequest(BaseModel):
    asset_ids: list[str] = Field(default_factory=list)
    workspace_id: Optional[str] = Field(default=None, max_length=64)
    modality: Optional[str] = Field(default=None, max_length=32)
    status: Optional[str] = Field(default=None, max_length=32)
    operation: AssetProcessingOperationRequest
    priority: Optional[int] = None
    max_attempts: Optional[int] = None


class AssetProcessingJobClaimRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    operator_name: Optional[str] = Field(default=None, max_length=128)
    lease_seconds: Optional[int] = None


class AssetProcessingJobHeartbeatRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    lease_seconds: Optional[int] = None


class AssetProcessingJobCompleteRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    output_asset_id: str = Field(min_length=1, max_length=64)
    metrics: Dict[str, Any] = Field(default_factory=dict)


class AssetProcessingJobFailRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1)
    details: Dict[str, Any] = Field(default_factory=dict)


class AssetProcessingJobExecuteNextRequest(BaseModel):
    worker_id: Optional[str] = Field(default=None, max_length=128)
    operator_name: Optional[str] = Field(default=None, max_length=128)
    lease_seconds: Optional[int] = None


class AssetProcessingJobExecuteQueuedRequest(BaseModel):
    worker_id: Optional[str] = Field(default=None, max_length=128)
    operator_name: Optional[str] = Field(default=None, max_length=128)
    lease_seconds: Optional[int] = None
    limit: Optional[int] = Field(default=None, ge=1)
    concurrency: Optional[int] = Field(default=None, ge=1)


class AssetProcessingWorkerRegisterRequest(BaseModel):
    worker_id: str = Field(min_length=1, max_length=128)
    display_name: Optional[str] = Field(default=None, max_length=255)
    operators: list[str] = Field(default_factory=list)
    modalities: list[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class AssetProcessingWorkerHeartbeatRequest(BaseModel):
    active_job_id: Optional[str] = Field(default=None, max_length=64)
    metadata: Optional[Dict[str, Any]] = None


def _service(request: Request) -> AssetCatalogService:
    return AssetCatalogService(get_config(request), get_db(request))


def _workspace_service(request: Request) -> AssetWorkspaceService:
    return AssetWorkspaceService(get_config(request), get_db(request))


def _integrity_coordinator(request: Request) -> StorageIntegrityCoordinator:
    return StorageIntegrityCoordinator(get_config(request), get_db(request))


def _processing_job_service(request: Request) -> AssetProcessingJobService:
    return AssetProcessingJobService(get_config(request), get_db(request))


def _local_processing_service(request: Request) -> LocalProcessingExecutorService:
    return LocalProcessingExecutorService(get_config(request), get_db(request))


def _operator_registry(request: Request) -> ProcessingOperatorRegistry:
    return ProcessingOperatorRegistry(get_config(request))


def _worker_directory(request: Request) -> ProcessingWorkerDirectoryService:
    return ProcessingWorkerDirectoryService(get_config(request), get_db(request))


def _raise_domain_error(exc: Exception) -> None:
    if isinstance(exc, AssetNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, AssetConflictError):
        raise HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, AssetValidationError):
        raise HTTPException(status_code=400, detail=str(exc))
    raise exc


@router.post("/workspaces", status_code=status.HTTP_201_CREATED)
async def create_asset_workspace(payload: AssetWorkspaceCreateRequest, request: Request):
    try:
        return _workspace_service(request).create_workspace(payload.model_dump())
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.get("/workspaces")
async def list_asset_workspaces(
    request: Request,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    limit: Optional[int] = Query(default=None, ge=1),
    offset: int = Query(default=0, ge=0),
):
    try:
        return _workspace_service(request).list_workspaces(
            status=status_filter,
            limit=limit,
            offset=offset,
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("", status_code=status.HTTP_201_CREATED)
async def register_asset(payload: AssetCreateRequest, request: Request):
    try:
        return _service(request).register_asset(payload.model_dump())
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.get("")
async def list_assets(
    request: Request,
    modality: Optional[str] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    include_legacy: bool = True,
    limit: Optional[int] = Query(default=None, ge=1),
    offset: int = Query(default=0, ge=0),
    workspace_id: Optional[str] = Query(default=None, max_length=64),
):
    try:
        return _service(request).list_assets(
            modality=modality,
            status=status_filter,
            include_legacy=include_legacy,
            limit=limit,
            offset=offset,
            workspace_id=workspace_id,
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.get("/summary")
async def get_asset_summary(
    request: Request,
    background_tasks: BackgroundTasks,
    include_legacy: bool = True,
    workspace_id: Optional[str] = Query(default=None, max_length=64),
):
    config = get_config(request)
    db = get_db(request)
    integrity = None
    if (
        not workspace_id
        and
        hasattr(db, "get_latest_completed_storage_integrity_scan")
        and config.get("storage.integrity.sources")
    ):
        integrity = StorageIntegrityCoordinator(config, db).ensure_fresh(
            background_tasks
        )
        if not include_legacy:
            integrity = StorageIntegrityService(config, db).get_status(
                include_legacy=False
            )
    return _service(request).get_summary(
        include_legacy=include_legacy,
        storage_integrity=integrity,
        workspace_id=workspace_id,
    )


@router.get("/capabilities")
async def get_asset_capabilities(request: Request):
    return _service(request).get_capabilities()


@router.post(
    "/storage-integrity/scans",
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_storage_integrity_scan(
    request: Request,
    background_tasks: BackgroundTasks,
):
    return _integrity_coordinator(request).start_manual(background_tasks)


@router.get("/storage-integrity/status")
async def get_storage_integrity_status(request: Request):
    return StorageIntegrityService(
        get_config(request),
        get_db(request),
    ).get_status()


@router.get("/storage-integrity/issues")
async def get_storage_integrity_issues(
    request: Request,
    limit: Optional[int] = Query(default=None, ge=1),
):
    try:
        return StorageIntegrityService(
            get_config(request),
            get_db(request),
        ).list_issues(limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/processing-operators")
async def list_processing_operators(
    request: Request,
    modality: Optional[str] = None,
):
    try:
        return _operator_registry(request).list_operators(modality=modality)
    except AssetValidationError as exc:
        _raise_domain_error(exc)


@router.get("/processing-workers")
async def list_processing_workers(
    request: Request,
    operator_name: Optional[str] = None,
    modality: Optional[str] = None,
    worker_status: Optional[str] = Query(default=None, alias="status"),
    limit: Optional[int] = Query(default=None, ge=1),
):
    try:
        return _worker_directory(request).list_workers(
            operator_name=operator_name,
            modality=modality,
            status=worker_status,
            limit=limit,
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/processing-workers/register")
async def register_processing_worker(
    payload: AssetProcessingWorkerRegisterRequest,
    request: Request,
):
    try:
        return _worker_directory(request).register_worker(payload.model_dump())
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/processing-workers/{worker_id}/heartbeat")
async def heartbeat_processing_worker(
    worker_id: str,
    payload: AssetProcessingWorkerHeartbeatRequest,
    request: Request,
):
    try:
        return _worker_directory(request).heartbeat_worker(
            worker_id,
            payload.model_dump(),
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.get("/processing-jobs")
async def list_asset_processing_jobs(
    request: Request,
    asset_id: Optional[str] = None,
    job_status: Optional[str] = Query(default=None, alias="status"),
    workspace_id: Optional[str] = Query(default=None, max_length=64),
    limit: Optional[int] = Query(default=None, ge=1),
):
    try:
        return _processing_job_service(request).list_jobs(
            asset_id=asset_id,
            status=job_status,
            workspace_id=workspace_id,
            limit=limit,
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/processing-jobs/claim")
async def claim_asset_processing_job(
    payload: AssetProcessingJobClaimRequest,
    request: Request,
):
    try:
        return _processing_job_service(request).claim_next(
            worker_id=payload.worker_id,
            operator_name=payload.operator_name,
            lease_seconds=payload.lease_seconds,
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/processing-jobs/recover-expired")
async def recover_expired_asset_processing_jobs(request: Request):
    return _processing_job_service(request).recover_expired_jobs()


@router.post(
    "/processing-jobs/batch",
    status_code=status.HTTP_201_CREATED,
)
async def create_asset_processing_jobs_batch(
    payload: AssetProcessingJobBatchCreateRequest,
    request: Request,
):
    try:
        return _processing_job_service(request).create_jobs(
            payload.model_dump(exclude_none=True),
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/processing-jobs/execute-next")
async def execute_next_asset_processing_job(
    payload: AssetProcessingJobExecuteNextRequest,
    request: Request,
):
    try:
        return _local_processing_service(request).execute_next(
            payload.model_dump(exclude_none=True),
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/processing-jobs/execute-queued")
async def execute_queued_asset_processing_jobs(
    payload: AssetProcessingJobExecuteQueuedRequest,
    request: Request,
):
    try:
        return _local_processing_service(request).execute_queued(
            payload.model_dump(exclude_none=True),
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.get("/processing-jobs/summary")
async def get_asset_processing_job_summary(
    request: Request,
    workspace_id: Optional[str] = Query(default=None, max_length=64),
):
    try:
        return _processing_job_service(request).get_summary(
            workspace_id=workspace_id,
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.get("/processing-jobs/{job_id}/events")
async def list_asset_processing_job_events(
    job_id: str,
    request: Request,
    limit: Optional[int] = Query(default=None, ge=1),
):
    try:
        return _processing_job_service(request).list_events(
            job_id,
            limit=limit,
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.get("/processing-jobs/{job_id}")
async def get_asset_processing_job(job_id: str, request: Request):
    try:
        return _processing_job_service(request).get_job(job_id)
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.get("/annotation-quality")
async def get_asset_annotation_quality(
    request: Request,
    workspace_id: Optional[str] = Query(default=None, max_length=64),
):
    try:
        snapshot = AssetDatasetSnapshotService(
            get_config(request),
            get_db(request),
        ).create_snapshot(
            include_legacy=True,
            workspace_id=workspace_id,
        )
        return snapshot["annotation_quality"]
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/annotations/batch", status_code=status.HTTP_201_CREATED)
async def add_asset_annotations_batch(
    payload: AssetAnnotationBatchCreateRequest,
    request: Request,
):
    try:
        return _service(request).add_annotations_batch(payload.model_dump()["items"])
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/processing-jobs/{job_id}/heartbeat")
async def heartbeat_asset_processing_job(
    job_id: str,
    payload: AssetProcessingJobHeartbeatRequest,
    request: Request,
):
    try:
        return _processing_job_service(request).heartbeat_job(
            job_id,
            payload.model_dump(),
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/processing-jobs/{job_id}/complete")
async def complete_asset_processing_job(
    job_id: str,
    payload: AssetProcessingJobCompleteRequest,
    request: Request,
):
    try:
        return _processing_job_service(request).complete_job(
            job_id,
            payload.model_dump(),
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/processing-jobs/{job_id}/fail")
async def fail_asset_processing_job(
    job_id: str,
    payload: AssetProcessingJobFailRequest,
    request: Request,
):
    try:
        return _processing_job_service(request).fail_job(
            job_id,
            payload.model_dump(),
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/processing-jobs/{job_id}/retry")
async def retry_asset_processing_job(job_id: str, request: Request):
    try:
        return _processing_job_service(request).retry_job(job_id)
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post(
    "/{asset_id}/processing-jobs",
    status_code=status.HTTP_201_CREATED,
)
async def create_asset_processing_job(
    asset_id: str,
    payload: AssetProcessingJobCreateRequest,
    request: Request,
):
    try:
        return _processing_job_service(request).create_job(
            asset_id,
            payload.model_dump(),
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.get("/{asset_id}")
async def get_asset(asset_id: str, request: Request):
    try:
        return _service(request).get_asset(asset_id)
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.patch("/{asset_id}/status")
async def update_asset_status(
    asset_id: str,
    payload: AssetStatusUpdateRequest,
    request: Request,
):
    try:
        return _service(request).transition_status(asset_id, payload.status)
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/{asset_id}/derivations", status_code=status.HTTP_201_CREATED)
async def register_asset_derivation(
    asset_id: str,
    payload: AssetDerivationCreateRequest,
    request: Request,
):
    try:
        return _service(request).register_derivation(
            asset_id,
            payload.model_dump(),
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.get("/{asset_id}/lineage")
async def get_asset_lineage(asset_id: str, request: Request):
    try:
        return _service(request).get_lineage(asset_id)
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.post("/{asset_id}/annotations", status_code=status.HTTP_201_CREATED)
async def add_asset_annotation(
    asset_id: str,
    payload: AssetAnnotationCreateRequest,
    request: Request,
):
    try:
        return _service(request).add_annotation(asset_id, payload.model_dump())
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)


@router.get("/{asset_id}/annotations")
async def get_asset_annotations(
    asset_id: str,
    request: Request,
    annotation_type: Optional[str] = None,
    latest_only: bool = True,
):
    try:
        return _service(request).get_annotations(
            asset_id,
            annotation_type=annotation_type,
            latest_only=latest_only,
        )
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_domain_error(exc)

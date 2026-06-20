from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from src.api.dependencies import get_config, get_db
from src.crawler.interactive_session import (
    CrawlerSessionVerifier,
    InteractiveSessionManager,
    InteractiveSessionOperationError,
)
from src.crawler.session_vault import (
    CrawlerSessionVault,
    CrawlerSessionVaultError,
)
from src.security.auth import require_admin_access


router = APIRouter()
interactive_session_manager = InteractiveSessionManager()
crawler_session_verifier = CrawlerSessionVerifier()


class SessionImportRequest(BaseModel):
    profile_id: str
    label: str
    allowed_domains: list[str]
    storage_state: dict[str, Any]


class SessionEnabledRequest(BaseModel):
    enabled: bool


class InteractiveSessionStartRequest(BaseModel):
    profile_id: str
    label: str
    allowed_domains: list[str]
    login_url: str


class SessionVerifyRequest(BaseModel):
    target_url: str


def _vault(request: Request) -> CrawlerSessionVault:
    return CrawlerSessionVault(get_config(request), get_db(request))


@router.get("/crawler-sessions")
async def list_crawler_sessions(request: Request):
    return _vault(request).list_profiles()


@router.post(
    "/crawler-sessions/import",
    dependencies=[Depends(require_admin_access)],
)
async def import_crawler_session(
    payload: SessionImportRequest,
    request: Request,
):
    try:
        return _vault(request).save_imported_profile(
            profile_id=payload.profile_id,
            label=payload.label,
            allowed_domains=payload.allowed_domains,
            storage_state=payload.storage_state,
            source="import",
        )
    except CrawlerSessionVaultError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch(
    "/crawler-sessions/{profile_id}",
    dependencies=[Depends(require_admin_access)],
)
async def update_crawler_session(
    profile_id: str,
    payload: SessionEnabledRequest,
    request: Request,
):
    try:
        return _vault(request).set_enabled(profile_id, payload.enabled)
    except CrawlerSessionVaultError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete(
    "/crawler-sessions/{profile_id}",
    dependencies=[Depends(require_admin_access)],
)
async def delete_crawler_session(profile_id: str, request: Request):
    try:
        _vault(request).delete_profile(profile_id)
        return {"status": "success", "profile_id": profile_id}
    except CrawlerSessionVaultError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/crawler-sessions/{profile_id}/verify",
    dependencies=[Depends(require_admin_access)],
)
async def verify_crawler_session(
    profile_id: str,
    payload: SessionVerifyRequest,
    request: Request,
):
    try:
        return crawler_session_verifier.verify(
            config=get_config(request),
            db=get_db(request),
            profile_id=profile_id,
            target_url=payload.target_url,
        )
    except (CrawlerSessionVaultError, InteractiveSessionOperationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Session verification failed: {exc}",
        ) from exc


@router.post(
    "/crawler-sessions/interactive/start",
    dependencies=[Depends(require_admin_access)],
)
async def start_interactive_crawler_session(
    payload: InteractiveSessionStartRequest,
    request: Request,
):
    try:
        return interactive_session_manager.start(
            config=get_config(request),
            db=get_db(request),
            profile_id=payload.profile_id,
            label=payload.label,
            allowed_domains=payload.allowed_domains,
            login_url=payload.login_url,
        )
    except (CrawlerSessionVaultError, InteractiveSessionOperationError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get(
    "/crawler-sessions/interactive/{operation_id}",
    dependencies=[Depends(require_admin_access)],
)
async def get_interactive_crawler_session(operation_id: str):
    try:
        return interactive_session_manager.get_status(operation_id)
    except InteractiveSessionOperationError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/crawler-sessions/interactive/{operation_id}/capture",
    dependencies=[Depends(require_admin_access)],
)
async def capture_interactive_crawler_session(operation_id: str):
    try:
        return interactive_session_manager.capture(operation_id)
    except InteractiveSessionOperationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post(
    "/crawler-sessions/interactive/{operation_id}/cancel",
    dependencies=[Depends(require_admin_access)],
)
async def cancel_interactive_crawler_session(operation_id: str):
    try:
        return interactive_session_manager.cancel(operation_id)
    except InteractiveSessionOperationError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

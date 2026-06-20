from fastapi import APIRouter, Depends, HTTPException, Request

from src.api.dependencies import get_config
from src.operations.database_recovery import (
    DatabaseRecoveryError,
    DatabaseRecoveryService,
)
from src.security.auth import require_admin_access


router = APIRouter(
    prefix="/recovery",
    tags=["recovery"],
    dependencies=[Depends(require_admin_access)],
)


def _service(request: Request) -> DatabaseRecoveryService:
    return DatabaseRecoveryService(get_config(request))


def _run(operation):
    try:
        return operation()
    except DatabaseRecoveryError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/database/backups")
async def list_database_backups(request: Request):
    return _run(lambda: _service(request).list_backups())


@router.post("/database/backups", status_code=201)
async def create_database_backup(request: Request):
    return _run(lambda: _service(request).create_backup())


@router.post("/database/backups/{filename}/verify")
async def verify_database_backup(filename: str, request: Request):
    return _run(lambda: _service(request).verify_backup(filename))


@router.post("/database/backups/{filename}/restore-preflight")
async def preflight_database_restore(filename: str, request: Request):
    return _run(lambda: _service(request).build_restore_preflight(filename))


import os
import time
import shutil
import hashlib
import json
import re
from pathlib import Path
from fastapi import APIRouter, HTTPException, UploadFile, Request, Depends
from pydantic import BaseModel
from typing import Optional

from src.api.dependencies import get_config, get_db
from src.api.rate_limiter import common_rate_limiter
from src.assets.catalog import (
    AssetConflictError,
    AssetNotFoundError,
    AssetValidationError,
)
from src.assets.upload_registration import UploadAssetRegistrationService
from src.config.config_manager import ConfigManager
from src.security.auth import require_admin_access

router = APIRouter()
UPLOAD_ID_PATTERN = re.compile(r"^[a-fA-F0-9]{32}$")
UPLOAD_FINGERPRINT_PATTERN = re.compile(r"^(?:[a-fA-F0-9]{32}|[a-fA-F0-9]{64}(?:_\d+)?)$")
UPLOAD_METADATA_FILENAME = "upload_metadata.json"


def _safe_filename(filename: str) -> str:
    if not filename:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    normalized = filename.replace("\\", "/")
    safe_name = os.path.basename(normalized)
    if safe_name != filename or safe_name in {"", ".", ".."}:
        raise HTTPException(status_code=400, detail="Invalid filename.")
    return safe_name


def _validate_upload_id(upload_id: str) -> None:
    if not UPLOAD_ID_PATTERN.fullmatch(upload_id or ""):
        raise HTTPException(status_code=400, detail="Invalid upload_id.")


def _get_positive_int_config(config: ConfigManager, key_path: str) -> int:
    value = int(config.get(key_path))
    if value <= 0:
        raise HTTPException(status_code=500, detail=f"Invalid config value: {key_path}.")
    return value


def _get_fingerprint_prefix_bytes(config: ConfigManager) -> int:
    return _get_positive_int_config(config, "storage.upload.fingerprint_prefix_bytes")


def _target_dir_for_type(config: ConfigManager, file_type: str) -> Path:
    if file_type == "model":
        return Path(config.get("storage.model_dir")).resolve()
    modality_subdirectories = config.get(
        "storage.upload.modality_subdirectories"
    )
    if isinstance(modality_subdirectories, dict) and file_type in modality_subdirectories:
        raw_dir = Path(config.get("storage.raw_data_dir")).resolve()
        subdirectory = str(modality_subdirectories[file_type] or "").strip()
        return (raw_dir / subdirectory).resolve() if subdirectory else raw_dir
    raise HTTPException(status_code=400, detail="Unsupported file_type.")


def _allowed_extensions_for_type(config: ConfigManager, file_type: str) -> set:
    if file_type == "model":
        config_key = "storage.upload.allowed_model_extensions"
        raw_extensions = config.get(config_key)
    else:
        config_key = "storage.upload.allowed_extensions_by_modality"
        extension_mapping = config.get(config_key)
        raw_extensions = (
            extension_mapping.get(file_type)
            if isinstance(extension_mapping, dict)
            else None
        )
    if not raw_extensions:
        if file_type != "model":
            raise HTTPException(status_code=400, detail="Unsupported file_type.")
        raise HTTPException(
            status_code=500,
            detail=f"Invalid config value: {config_key}.",
        )
    return {str(ext).lower() for ext in raw_extensions}


def _validate_extension(config: ConfigManager, filename: str, file_type: str) -> None:
    ext = os.path.splitext(filename)[1].lower()
    if ext not in _allowed_extensions_for_type(config, file_type):
        raise HTTPException(status_code=400, detail=f"Unsupported {file_type} file format.")


def _resolve_inside_dir(base_dir: Path, filename: str) -> Path:
    base_dir.mkdir(parents=True, exist_ok=True)
    target_path = (base_dir / _safe_filename(filename)).resolve()
    if os.path.commonpath([str(base_dir), str(target_path)]) != str(base_dir):
        raise HTTPException(status_code=400, detail="Invalid filename.")
    return target_path


def _temp_upload_dir(config: ConfigManager, upload_id: str) -> Path:
    _validate_upload_id(upload_id)
    base_dir = Path(config.get("storage.temp_upload_dir")).resolve()
    temp_dir = (base_dir / upload_id).resolve()
    if os.path.commonpath([str(base_dir), str(temp_dir)]) != str(base_dir):
        raise HTTPException(status_code=400, detail="Invalid upload_id.")
    return temp_dir


def _validate_upload_metadata(config: ConfigManager, req: "UploadInitRequest") -> str:
    safe_name = _safe_filename(req.filename)
    _validate_extension(config, safe_name, req.file_type)
    if req.total_size <= 0:
        raise HTTPException(status_code=400, detail="total_size must be positive.")
    max_size = int(config.get("storage.upload.max_total_size_bytes", 0) or 0)
    if max_size > 0 and req.total_size > max_size:
        raise HTTPException(status_code=413, detail="File exceeds configured upload size limit.")
    if not UPLOAD_FINGERPRINT_PATTERN.fullmatch(req.file_md5 or ""):
        raise HTTPException(status_code=400, detail="Invalid file fingerprint.")
    return safe_name


def _metadata_path(temp_dir: Path) -> Path:
    return temp_dir / UPLOAD_METADATA_FILENAME


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _write_upload_metadata(temp_dir: Path, req: "UploadInitRequest", safe_filename: str, chunk_size: int) -> None:
    metadata = {
        "filename": safe_filename,
        "total_size": req.total_size,
        "file_fingerprint": req.file_md5,
        "file_type": req.file_type,
        "chunk_size": chunk_size,
        "workspace_id": req.workspace_id,
    }
    temp_path = temp_dir / f"{UPLOAD_METADATA_FILENAME}.tmp"
    metadata_path = _metadata_path(temp_dir)
    with open(temp_path, "w", encoding="utf-8") as handle:
        json.dump(metadata, handle, ensure_ascii=False)
    try:
        os.replace(temp_path, metadata_path)
    except PermissionError:
        with open(metadata_path, "w", encoding="utf-8") as handle:
            json.dump(metadata, handle, ensure_ascii=False)
        _safe_unlink(temp_path)


def _commit_upload_file(temp_path: Path, target_path: Path) -> None:
    try:
        os.replace(temp_path, target_path)
    except PermissionError:
        shutil.copyfile(temp_path, target_path)
        _safe_unlink(temp_path)


def _read_upload_metadata(temp_dir: Path) -> dict:
    metadata_file = _metadata_path(temp_dir)
    if not metadata_file.exists():
        raise HTTPException(status_code=400, detail="Upload metadata is missing. Please reinitialize upload.")
    try:
        with open(metadata_file, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail=f"Upload metadata is invalid: {exc}")


def _verify_existing_file(path: Path, total_size: int, fingerprint: str, config: ConfigManager) -> bool:
    if not path.exists() or path.stat().st_size != total_size:
        return False
    return _file_matches_fingerprint(path, total_size, fingerprint, config)


def _file_matches_fingerprint(path: Path, total_size: int, fingerprint: str, config: ConfigManager) -> bool:
    if "_" in fingerprint:
        digest, size_text = fingerprint.split("_", 1)
        try:
            if int(size_text) != total_size:
                return False
        except ValueError:
            return False
        prefix_bytes = _get_fingerprint_prefix_bytes(config)
        with open(path, "rb") as handle:
            data = handle.read(prefix_bytes)
        return hashlib.sha256(data).hexdigest().lower() == digest.lower()

    if len(fingerprint) == 32:
        hasher = hashlib.md5()
    elif len(fingerprint) == 64:
        hasher = hashlib.sha256()
    else:
        return False

    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest().lower() == fingerprint.lower()


def _collect_chunk_parts(temp_dir: Path) -> dict:
    parts = {}
    for filename in os.listdir(temp_dir):
        match = re.fullmatch(r"part_(\d+)", filename)
        if not match:
            continue
        idx = int(match.group(1))
        parts[idx] = temp_dir / filename
    return parts


def _validate_chunk_parts(parts: dict, total_size: int, chunk_size: int) -> None:
    expected_total_chunks = (total_size + chunk_size - 1) // chunk_size
    expected_indices = set(range(expected_total_chunks))
    actual_indices = set(parts)
    if actual_indices != expected_indices:
        missing = sorted(expected_indices - actual_indices)
        extra = sorted(actual_indices - expected_indices)
        detail = "Incomplete upload chunks."
        if missing:
            detail += f" Missing: {missing[:10]}."
        if extra:
            detail += f" Extra: {extra[:10]}."
        raise HTTPException(status_code=400, detail=detail)

    for idx in range(expected_total_chunks):
        part_path = parts[idx]
        expected_size = chunk_size
        if idx == expected_total_chunks - 1:
            expected_size = total_size - chunk_size * (expected_total_chunks - 1)
        if part_path.stat().st_size != expected_size:
            raise HTTPException(status_code=400, detail=f"Invalid chunk size at index {idx}.")

class UploadInitRequest(BaseModel):
    filename: str
    total_size: int
    file_md5: str
    file_type: str  # 'image', 'model' or 'video'
    workspace_id: Optional[str] = None

class UploadCompleteRequest(BaseModel):
    upload_id: str
    filename: str
    file_type: str
    workspace_id: Optional[str] = None


def _raise_asset_registration_error(exc: Exception) -> None:
    if isinstance(exc, AssetNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, AssetConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, AssetValidationError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise exc


def _register_verified_upload(
    *,
    config: ConfigManager,
    db,
    upload_id: str,
    filename: str,
    file_type: str,
    file_path: Path,
    fingerprint: str,
    workspace_id: Optional[str],
) -> dict:
    if file_type == "model":
        return {}
    registration = UploadAssetRegistrationService(config, db).register(
        upload_id=upload_id,
        filename=filename,
        local_path=str(file_path),
        modality=file_type,
        fingerprint=fingerprint,
        workspace_id=workspace_id,
    )
    payload = {
        "asset_registration": {
            "enabled": registration["enabled"],
            "workspace_id": registration["workspace_id"],
        }
    }
    if registration.get("asset"):
        payload["asset"] = registration["asset"]
    if registration.get("image_id") is not None:
        payload["image_id"] = registration["image_id"]
    if registration.get("video_task_id"):
        payload["video_task_id"] = registration["video_task_id"]
    return payload

@router.post("/upload/init")
async def init_chunk_upload(req: UploadInitRequest, request: Request):
    """
    初始化分片上传任务。支持秒传校验，并返回已上传成功的断点分片索引列表。
    """
    config = get_config(request)
    safe_filename = _validate_upload_metadata(config, req)
    db = get_db(request)
    try:
        workspace_id = UploadAssetRegistrationService(
            config,
            db,
        ).validate_workspace(req.workspace_id)
    except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
        _raise_asset_registration_error(exc)
    req.workspace_id = workspace_id

    # 确定目标保存路径
    target_dir = _target_dir_for_type(config, req.file_type)
    target_path = _resolve_inside_dir(target_dir, safe_filename)
    upload_id = hashlib.md5(
        f"{req.file_md5}_{safe_filename}_{req.total_size}".encode()
    ).hexdigest()

    # 秒传判断：文件存在且指纹匹配，判定为相同文件
    if _verify_existing_file(target_path, req.total_size, req.file_md5, config):
        payload = {
            "status": "completed",
            "message": "秒传成功：检测到完全一致的相同文件已物理解密驻留在服务器。",
            "file_path": str(target_path),
            "filename": safe_filename
        }
        try:
            payload.update(
                _register_verified_upload(
                    config=config,
                    db=db,
                    upload_id=upload_id,
                    filename=safe_filename,
                    file_type=req.file_type,
                    file_path=target_path,
                    fingerprint=req.file_md5,
                    workspace_id=workspace_id,
                )
            )
        except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
            _raise_asset_registration_error(exc)
        return payload

    # 基于静态元数据计算恒定的上传 ID，支持断点续传
    temp_dir = _temp_upload_dir(config, upload_id)
    temp_dir.mkdir(parents=True, exist_ok=True)
    chunk_size = _get_positive_int_config(config, "storage.upload.chunk_size_bytes")
    _write_upload_metadata(temp_dir, req, safe_filename, chunk_size)

    # 扫描已完成接收的临时分片
    uploaded_chunks = []
    if temp_dir.exists():
        for item in os.listdir(temp_dir):
            if item.startswith("part_"):
                try:
                    idx = int(item.split("_")[1])
                    if os.path.getsize(temp_dir / item) > 0:
                        uploaded_chunks.append(idx)
                except (ValueError, IndexError):
                    pass

    return {
        "status": "processing",
        "upload_id": upload_id,
        "chunk_size": chunk_size,
        "uploaded_chunks": sorted(uploaded_chunks),
        "message": "Upload session initialized. Please start sending chunks."
    }

@router.post("/upload/chunk", dependencies=[Depends(common_rate_limiter)])
async def upload_file_chunk(
    upload_id: str,
    chunk_index: int,
    file: UploadFile,
    request: Request
):
    """
    接收单个分片并写入临时缓存目录
    """
    config = get_config(request)
    if chunk_index < 0:
        raise HTTPException(status_code=400, detail="chunk_index must be non-negative.")
    temp_dir = _temp_upload_dir(config, upload_id)
    if not temp_dir.exists():
        raise HTTPException(status_code=400, detail="Invalid upload session or upload expired.")

    chunk_path = temp_dir / f"part_{chunk_index}"
    try:
        with open(chunk_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        return {"status": "success", "chunk_index": chunk_index}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to write chunk {chunk_index}: {str(e)}")

@router.post("/upload/complete", dependencies=[Depends(common_rate_limiter)])
async def complete_chunk_upload(req: UploadCompleteRequest, request: Request):
    """
    分片接收全部完毕，执行物理拼接合并并自动完成资产库注册
    """
    config = get_config(request)
    safe_filename = _safe_filename(req.filename)
    temp_dir = _temp_upload_dir(config, req.upload_id)

    if not temp_dir.exists():
        raise HTTPException(status_code=400, detail="Upload session not found.")

    metadata = _read_upload_metadata(temp_dir)
    if metadata.get("filename") != safe_filename or metadata.get("file_type") != req.file_type:
        raise HTTPException(status_code=400, detail="Upload metadata does not match complete request.")
    metadata_workspace_id = metadata.get("workspace_id")
    if (
        req.workspace_id is not None
        and req.workspace_id != metadata_workspace_id
    ):
        raise HTTPException(
            status_code=400,
            detail="Upload workspace does not match the initialized session.",
        )
    workspace_id = metadata_workspace_id

    target_dir = _target_dir_for_type(config, req.file_type)
    target_path = _resolve_inside_dir(target_dir, safe_filename)
    temp_target_path = target_path.with_name(f".{target_path.name}.{req.upload_id}.tmp")

    try:
        total_size = int(metadata["total_size"])
        chunk_size = int(metadata["chunk_size"])
        file_fingerprint = metadata["file_fingerprint"]
        parts = _collect_chunk_parts(temp_dir)
        _validate_chunk_parts(parts, total_size, chunk_size)

        # 顺序执行拼接合并 (防内存溢出，以 1MB Buffer 流式写入)
        with open(temp_target_path, "wb") as outfile:
            for idx in range(len(parts)):
                part_path = parts[idx]
                with open(part_path, "rb") as infile:
                    while True:
                        chunk = infile.read(1024 * 1024)
                        if not chunk:
                            break
                        outfile.write(chunk)

        if temp_target_path.stat().st_size != total_size:
            raise HTTPException(status_code=400, detail="Merged file size does not match upload metadata.")
        if not _file_matches_fingerprint(temp_target_path, total_size, file_fingerprint, config):
            raise HTTPException(status_code=400, detail="Merged file fingerprint does not match upload metadata.")

        _commit_upload_file(temp_target_path, target_path)

        # 拼接成功后，擦除临时目录
        payload = {"status": "success", "file_path": str(target_path), "filename": safe_filename}

        try:
            payload.update(
                _register_verified_upload(
                    config=config,
                    db=get_db(request),
                    upload_id=req.upload_id,
                    filename=safe_filename,
                    file_type=req.file_type,
                    file_path=target_path,
                    fingerprint=file_fingerprint,
                    workspace_id=workspace_id,
                )
            )
        except (AssetValidationError, AssetConflictError, AssetNotFoundError) as exc:
            _raise_asset_registration_error(exc)

        # 如果是视频文件，则同时在数据库中自动注册（向后兼容物理视频入库）
        shutil.rmtree(temp_dir, ignore_errors=True)
        return payload
    except HTTPException:
        if temp_target_path.exists():
            _safe_unlink(temp_target_path)
        raise
    except Exception as e:
        if temp_target_path.exists():
            _safe_unlink(temp_target_path)
        raise HTTPException(status_code=500, detail=f"Failed to merge chunks: {str(e)}")

@router.post("/upload-model", dependencies=[Depends(require_admin_access)])
async def upload_model(request: Request):
    """
    上传权重文件至模型存储目录
    """
    form = await request.form()
    file = form.get("file")
    if not file or not isinstance(file, UploadFile):
        raise HTTPException(status_code=400, detail="No model file provided.")

    config = get_config(request)
    safe_filename = _safe_filename(file.filename)
    model_dir = Path(config.get("storage.model_dir")).resolve()

    ext = os.path.splitext(safe_filename)[1].lower()
    allowed_exts = set(config.get("storage.upload.allowed_model_extensions"))
    if ext not in allowed_exts:
        raise HTTPException(status_code=400, detail="Unsupported model format. Must be .onnx, .pth or .pt")

    save_path = _resolve_inside_dir(model_dir, safe_filename)
    try:
        with open(save_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        return {"status": "success", "model_path": str(save_path), "filename": safe_filename}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Model upload failed: {str(e)}")

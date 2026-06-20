import os
import time
import uuid
import json
from fastapi import APIRouter, HTTPException, BackgroundTasks, Query, Request
from fastapi.responses import FileResponse

from src.api.dependencies import get_config, get_db
from src.assets.catalog import AssetNotFoundError
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.exporter.dataset_exporter import DatasetExporter
from src.exporter.export_readiness import ExportReadinessService, SUPPORTED_EXPORT_FORMATS
from src.security.path_policy import resolve_path_inside, safe_filename

router = APIRouter()


def resolve_export_download_path(config: ConfigManager, zip_path: str | None) -> str:
    if not zip_path:
        raise HTTPException(status_code=404, detail="Export zip file not found on disk.")

    try:
        return str(resolve_path_inside(
            zip_path,
            [config.get("storage.export_dir", "data/exports")],
            must_exist=True,
            allowed_extensions={".zip"},
        ))
    except ValueError as exc:
        message = str(exc)
        if "existing file" in message:
            raise HTTPException(status_code=404, detail="Export zip file not found on disk.") from exc
        raise HTTPException(status_code=403, detail=message) from exc


def resolve_export_download_filename(filename: str | None) -> str:
    try:
        return safe_filename(filename or "dataset.zip")
    except ValueError:
        return "dataset.zip"

def run_export_task(task_id: str, format: str, config: ConfigManager, db: DBManager):
    status_key = f"export_status_{task_id}"
    try:
        # 更新状态为 processing
        db.set_system_status(status_key, json.dumps({
            "status": "processing",
            "progress": 20,
            "message": "Export task initialized. Preparing files...",
            "zip_path": "",
            "filename": ""
        }, ensure_ascii=False))

        exporter = DatasetExporter(config, db)
        db.set_system_status(status_key, json.dumps({
            "status": "processing",
            "progress": 50,
            "message": f"Formatting {format.upper()} annotations and copying images...",
            "zip_path": "",
            "filename": ""
        }, ensure_ascii=False))

        zip_path = exporter.export_dataset(format)
        download_filename = f"{format.lower()}_dataset.zip"

        if not os.path.exists(zip_path):
            raise FileNotFoundError("Export zip file was not generated.")

        # 打包完成，持久化 ZIP 物理路径与状态
        db.set_system_status(status_key, json.dumps({
            "status": "completed",
            "progress": 100,
            "message": "Export completed. Ready for download.",
            "zip_path": zip_path,
            "filename": download_filename
        }, ensure_ascii=False))
    except Exception as e:
        db.set_system_status(status_key, json.dumps({
            "status": "failed",
            "progress": 0,
            "message": f"Export failed: {str(e)}",
            "zip_path": "",
            "filename": ""
        }, ensure_ascii=False))

@router.get("/export-dataset")
async def start_export_dataset(format: str, background_tasks: BackgroundTasks, request: Request):
    """
    数据集一键打包导出异步任务启动接口，支持 COCO、YOLO、VOC 或 KITTI 格式
    """
    if format not in SUPPORTED_EXPORT_FORMATS:
        allowed = "', '".join(SUPPORTED_EXPORT_FORMATS)
        raise HTTPException(status_code=400, detail=f"Invalid export format. Must be one of: '{allowed}'.")

    config = get_config(request)
    db = get_db(request)
    readiness = ExportReadinessService(config).evaluate(db, format)
    if not readiness["ready"]:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "Export dataset is not ready.",
                "readiness": readiness,
            },
        )

    task_id = str(uuid.uuid4())
    status_key = f"export_status_{task_id}"

    # 初始化状态写入数据库
    db.set_system_status(status_key, json.dumps({
        "status": "processing",
        "progress": 5,
        "message": "Scheduling export task in backend...",
        "zip_path": "",
        "filename": ""
    }, ensure_ascii=False))

    background_tasks.add_task(run_export_task, task_id, format, config, db)

    return {"status": "success", "task_id": task_id, "message": "Export task started in backend."}


@router.get("/export-dataset/readiness")
async def get_export_dataset_readiness(
    format: str,
    request: Request,
    workspace_id: str | None = Query(default=None, max_length=64),
):
    fmt = (format or "").lower()
    if fmt not in SUPPORTED_EXPORT_FORMATS:
        allowed = "', '".join(SUPPORTED_EXPORT_FORMATS)
        raise HTTPException(status_code=400, detail=f"Invalid export format. Must be one of: '{allowed}'.")

    config = get_config(request)
    db = get_db(request)
    try:
        return ExportReadinessService(config).evaluate(
            db,
            fmt,
            workspace_id=workspace_id,
        )
    except AssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/export-dataset/status")
async def get_export_status(task_id: str, request: Request):
    """
    获取数据集导出后台任务的实时进度状态
    """
    db = get_db(request)
    status_key = f"export_status_{task_id}"
    val = db.get_system_status(status_key)
    if not val:
        return {
            "status": "not_found",
            "progress": 0,
            "message": "Export task ID not found in system.",
            "zip_path": "",
            "filename": ""
        }
    return json.loads(val)

@router.get("/export-dataset/download")
async def download_exported_dataset(task_id: str, request: Request):
    """
    导出任务完成后，通过 task_id 下载生成的 ZIP 压缩包
    """
    config = get_config(request)
    db = get_db(request)
    status_key = f"export_status_{task_id}"
    val = db.get_system_status(status_key)
    if not val:
        raise HTTPException(status_code=404, detail="Export task not found.")

    status_dict = json.loads(val)
    if status_dict.get("status") != "completed":
        raise HTTPException(status_code=400, detail=f"Export is not ready. Current status: {status_dict.get('status')}")

    zip_path = resolve_export_download_path(config, status_dict.get("zip_path"))
    filename = resolve_export_download_filename(status_dict.get("filename"))

    return FileResponse(
        zip_path,
        media_type="application/zip",
        filename=filename
    )

@router.get("/dataset/classes")
async def get_dataset_classes(task_type: str, request: Request):
    """
    获取数据集中针对某种任务类型的所有已标定类别列表
    """
    db = get_db(request)
    try:
        labels = db.get_all_labels(task_type)
        return {"status": "success", "classes": labels}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to query dataset classes: {str(e)}")


@router.get("/dataset/class-distribution")
async def get_dataset_class_distribution(task_type: str, request: Request):
    """
    获取指定任务类型下真实标注标签的频率分布，供仪表盘展示。
    """
    db = get_db(request)
    try:
        distribution = db.get_label_distribution(task_type)
        return {"status": "success", "distribution": distribution}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to query dataset class distribution: {str(e)}")

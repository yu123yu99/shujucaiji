#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
数据采集-处理-标注-导出的一键式流水线 API 接口。
"""
import os
import uuid
import json
from typing import Optional, List, Dict, Any
from pydantic import BaseModel
from fastapi import APIRouter, HTTPException, BackgroundTasks, Query, Request

from src.api.dependencies import get_config, get_db
from src.assets.catalog import AssetNotFoundError
from src.integration.dataset_version import DatasetVersionService
from src.integration.pipeline_coordinator import PipelineCoordinator
from src.integration.training_preparation import TrainingPreparationSnapshotCoordinator
from src.integration.workspace_lifecycle import WorkspaceLifecycleService
from src.inference.api_adapter import APIModelAdapter
from src.assets.storage_integrity import StorageIntegrityCoordinator
from src.integration.dataset_readiness import DatasetReadinessService
from src.integration.generic_dataset_readiness import GenericDatasetReadinessService
from src.integration.dataset_version_binding import TrainingDatasetVersionBinding

router = APIRouter(prefix="/integration", tags=["integration"])

class PipelineRunRequest(BaseModel):
    url: str
    media_type: str  # "image" 或 "video"
    max_count: Optional[int] = None
    pipeline_configs: Optional[List[Dict[str, Any]]] = None
    prelabel_configs: Optional[Dict[str, Any]] = None
    export_format: Optional[str] = None


class DatasetVersionCreateRequest(BaseModel):
    task_id: str
    name: str
    description: Optional[str] = None


class CurrentDatasetVersionCreateRequest(BaseModel):
    name: str
    export_format: str
    description: Optional[str] = None
    workspace_id: Optional[str] = None


class TrainingPreparationReadinessRequest(BaseModel):
    label_map: Dict[str, int]
    task_type: Optional[str] = "classification"
    dataset_version_id: Optional[str] = None
    workspace_id: Optional[str] = None

def run_integration_pipeline_background(
    task_id: str,
    req_dict: dict,
    config: Any,
    db: Any
):
    """
    在后台线程中运行整套流水线。
    """
    coordinator = PipelineCoordinator(config, db)
    coordinator.run_pipeline(
        task_id=task_id,
        url=req_dict["url"],
        media_type=req_dict["media_type"],
        max_count=req_dict.get("max_count"),
        pipeline_configs=req_dict.get("pipeline_configs"),
        prelabel_configs=req_dict.get("prelabel_configs"),
        export_format=req_dict.get("export_format")
    )

@router.post("/run-pipeline")
async def start_integration_pipeline(
    req: PipelineRunRequest,
    background_tasks: BackgroundTasks,
    request: Request
):
    """
    启动“一键式数据集生成流水线”。
    按序执行：通用抓取 -> 预处理 (DAG) -> AI 预打标 -> 多格式数据集导出。
    """
    config = get_config(request)
    db = get_db(request)

    # 简单参数校验
    media_type = req.media_type.lower()
    if media_type not in ("image", "video"):
        raise HTTPException(status_code=400, detail="media_type 必须是 'image' 或 'video'。")

    if req.export_format:
        from src.exporter.export_readiness import SUPPORTED_EXPORT_FORMATS
        if req.export_format.lower() not in SUPPORTED_EXPORT_FORMATS:
            allowed = "', '".join(SUPPORTED_EXPORT_FORMATS)
            raise HTTPException(status_code=400, detail=f"不支持的导出格式。必须为以下格式之一: '{allowed}'")

    task_id = str(uuid.uuid4())
    status_key = f"pipeline_status_{task_id}"

    # 初始化状态
    db.set_system_status(status_key, json.dumps({
        "status": "processing",
        "progress": 5,
        "message": "数据集流水线异步任务已创建，准备抓取...",
        "task_id": task_id
    }, ensure_ascii=False))

    # 使用 BackgroundTasks 异步运行以防止堵塞主线程
    req_dict = req.model_dump()
    background_tasks.add_task(
        run_integration_pipeline_background,
        task_id,
        req_dict,
        config,
        db
    )

    return {
        "status": "success",
        "task_id": task_id,
        "message": "数据集流水线异步任务已启动。"
    }

@router.get("/run-pipeline/status")
async def get_integration_pipeline_status(task_id: str, request: Request):
    """
    获取一键式流水线后台任务的实时进度和返回结果。
    """
    db = get_db(request)
    status_key = f"pipeline_status_{task_id}"
    val = db.get_system_status(status_key)
    if not val:
        return {
            "status": "not_found",
            "progress": 0,
            "message": "未找到指定任务 ID 的流水线状态。"
        }
    return json.loads(val)


@router.get("/run-pipeline/manifest")
async def get_integration_pipeline_manifest(task_id: str, request: Request):
    """
    获取一键式流水线运行清单，供前端复盘、外部编排器和训练准备流程读取。
    """
    db = get_db(request)
    manifest_key = f"pipeline_manifest_{task_id}"
    val = db.get_system_status(manifest_key)
    if not val:
        raise HTTPException(status_code=404, detail="未找到指定任务 ID 的流水线运行清单。")
    try:
        return json.loads(val)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail=f"流水线运行清单解析失败: {str(exc)}")


@router.get("/workspace-lifecycle/summary")
async def get_workspace_lifecycle_summary(
    request: Request,
    background_tasks: BackgroundTasks,
):
    """
    汇总当前工作空间从数据采集、处理、标注、版本固化到训练准备的整体生命周期状态。
    """
    config = get_config(request)
    db = get_db(request)
    service = WorkspaceLifecycleService(config, db)
    integrity = None
    if (
        hasattr(db, "get_latest_completed_storage_integrity_scan")
        and config.get("storage.integrity.sources")
    ):
        integrity = StorageIntegrityCoordinator(config, db).ensure_fresh(
            background_tasks
        )
    return service.get_summary(storage_integrity=integrity)


@router.get("/training-preparation/summary")
async def get_training_preparation_summary(request: Request):
    """
    汇总训练准备状态：训练任务可用样本、导出格式预检和可复用数据集版本。
    """
    config = get_config(request)
    db = get_db(request)
    try:
        return TrainingPreparationSnapshotCoordinator(config, db).get_summary()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/training-preparation/readiness")
async def get_training_preparation_readiness(
    req: TrainingPreparationReadinessRequest,
    request: Request,
):
    config = get_config(request)
    db = get_db(request)
    try:
        if (req.task_type or "").strip().lower() == "generic":
            readiness = GenericDatasetReadinessService(config).evaluate(
                db,
                workspace_id=req.workspace_id,
            )
        else:
            readiness = DatasetReadinessService(config).evaluate(
                db,
                req.task_type or "classification",
                req.label_map,
            )
        binding = TrainingDatasetVersionBinding(config, db)
        dataset_version = binding.resolve(req.dataset_version_id)
        return binding.merge_with_readiness(readiness, dataset_version)
    except AssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/training-preparation/summary/refresh")
async def refresh_training_preparation_summary(request: Request):
    """
    强制刷新训练准备摘要快照，用于数据集版本或标注集变化后的手动同步。
    """
    config = get_config(request)
    db = get_db(request)
    try:
        return TrainingPreparationSnapshotCoordinator(config, db).refresh(
            trigger="manual"
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/dataset-versions/from-pipeline")
async def create_dataset_version_from_pipeline(req: DatasetVersionCreateRequest, request: Request):
    """
    基于一次流水线运行清单创建数据集版本快照，作为后续训练准备的稳定输入。
    """
    config = get_config(request)
    db = get_db(request)
    service = DatasetVersionService(config, db)
    try:
        return service.create_from_pipeline(
            task_id=req.task_id,
            name=req.name,
            description=req.description,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=500, detail=f"数据集版本快照解析失败: {str(exc)}")


@router.post("/dataset-versions/from-current-dataset")
async def create_dataset_version_from_current_dataset(
    req: CurrentDatasetVersionCreateRequest,
    request: Request,
):
    """
    将当前已标注资产先导出成指定训练格式，再固化为可复用的数据集版本。
    """
    config = get_config(request)
    db = get_db(request)
    service = DatasetVersionService(config, db)
    try:
        return service.create_from_current_dataset(
            name=req.name,
            description=req.description,
            export_format=req.export_format,
            workspace_id=req.workspace_id,
        )
    except AssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/dataset-versions")
async def list_dataset_versions(
    request: Request,
    workspace_id: Optional[str] = Query(default=None, max_length=64),
):
    """
    列出已创建的数据集版本快照，供训练入口和前端选择。
    """
    config = get_config(request)
    db = get_db(request)
    service = DatasetVersionService(config, db)
    try:
        return service.list_versions(workspace_id=workspace_id)
    except AssetNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/dataset-versions/{version_id}/training-summary")
async def get_dataset_version_training_summary(version_id: str, request: Request):
    """
    获取数据集版本的训练准备、标签分布和导出产物摘要。
    """
    config = get_config(request)
    db = get_db(request)
    service = DatasetVersionService(config, db)
    summary = service.get_training_summary(version_id)
    if not summary:
        raise HTTPException(status_code=404, detail="未找到指定数据集版本。")
    return summary


@router.get("/dataset-versions/{version_id}/lineage-summary")
async def get_dataset_version_lineage_summary(version_id: str, request: Request):
    """
    获取数据集版本从采集、处理、标注、导出到训练准备的生命周期追溯摘要。
    """
    config = get_config(request)
    db = get_db(request)
    service = DatasetVersionService(config, db)
    summary = service.get_lineage_summary(version_id)
    if not summary:
        raise HTTPException(status_code=404, detail="未找到指定数据集版本。")
    return summary


@router.get("/dataset-versions/{version_id}")
async def get_dataset_version(version_id: str, request: Request):
    """
    获取指定数据集版本快照。
    """
    config = get_config(request)
    db = get_db(request)
    service = DatasetVersionService(config, db)
    version = service.get_version(version_id)
    if not version:
        raise HTTPException(status_code=404, detail="未找到指定数据集版本。")
    return version


class PrelabelTestRequest(BaseModel):
    image_id: int
    task_type: str  # caption, vqa, multi_classification, classification, detection
    prompt: Optional[str] = None
    question: Optional[str] = None


@router.post("/test-prelabel")
async def test_prelabel(
    req: PrelabelTestRequest,
    request: Request
):
    """
    对指定的单张图片运行大模型预打标测试，返回预测结果供前端 Live 预览。
    """
    config = get_config(request)
    db = get_db(request)

    img = db.get_image_by_id(req.image_id)
    if not img or not img.get("local_path"):
        raise HTTPException(status_code=404, detail="未找到指定 ID 的图片样本记录")

    local_path = img["local_path"]
    if not os.path.exists(local_path):
        raise HTTPException(status_code=404, detail=f"物理磁盘图片不存在: {local_path}")

    adapter = APIModelAdapter(config)
    try:
        annotations = []
        task_type = req.task_type.lower()

        if task_type == "caption":
            desc = adapter.predict_caption(local_path, custom_prompt=req.prompt)
            annotations.append({
                "label": "caption",
                "text_payload": desc,
                "confidence": 0.9
            })
        elif task_type == "vqa":
            if not req.question:
                raise HTTPException(status_code=400, detail="VQA 任务必须提供 question 参数")
            ans = adapter.predict_vqa(local_path, question=req.question, custom_prompt=req.prompt)
            annotations.append({
                "label": "vqa",
                "text_payload": {"question": req.question, "answer": ans},
                "confidence": 0.9
            })
        elif task_type == "multi_classification":
            labels = adapter.predict_multi_classification(local_path, custom_prompt=req.prompt)
            annotations.append({
                "label": ",".join(labels) if labels else "none",
                "text_payload": labels,
                "confidence": 0.85
            })
        elif task_type == "classification":
            res = adapter.predict_classification(local_path)
            annotations.append({
                "label": res.get("label", "unknown"),
                "confidence": res.get("confidence", 0.9)
            })
        elif task_type == "detection":
            boxes = adapter.predict_detection(local_path)
            for box_item in boxes:
                annotations.append({
                    "label": box_item["label"],
                    "box": box_item["box"],
                    "confidence": box_item["confidence"]
                })
        else:
            raise HTTPException(status_code=400, detail=f"不支持的打标类型: {task_type}")

        return {
            "status": "success",
            "image_id": req.image_id,
            "task_type": task_type,
            "annotations": annotations
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"大模型打标预览生成失败: {str(e)}")

import os
import json
import asyncio
from typing import Optional, List, Dict, Any
from pydantic import BaseModel
from fastapi import APIRouter, HTTPException, Request
from src.api.dependencies import get_config, get_db

router = APIRouter(prefix="/annotations", tags=["annotation"])

@router.post("/label-studio/webhook")
async def label_studio_webhook(request: Request):
    """
    Label Studio 双向同步 Webhook 端点。
    接收 Label Studio 标注事件推送，提取数据并落库，标记图片为已标注状态。
    """
    config = get_config(request)
    db = get_db(request)

    try:
        payload = await request.json()
    except Exception as parse_err:
        raise HTTPException(status_code=400, detail=f"Invalid JSON payload: {parse_err}")

    # 1. 验证事件动作 (Label Studio webhook 通常推送 ANNOTATION_CREATED 或 ANNOTATION_UPDATED)
    action = payload.get("action", "")
    # 我们可以放行相关的动作
    allowed_actions = config.get("crawler.label_studio_webhook.allowed_actions", [
        "ANNOTATION_CREATED", "ANNOTATION_UPDATED", "annotation_created", "annotation_updated"
    ])
    if action and action not in allowed_actions:
        return {"status": "skipped", "message": f"Action '{action}' is not configured for synchronization."}

    # 2. 提取任务及关联的图片文件名
    task = payload.get("task", {})
    task_data = task.get("data", {})
    
    # 自动探测包含了图片路径的字段
    image_url = None
    for key, val in task_data.items():
        if isinstance(val, str) and (val.lower().endswith(('.jpg', '.jpeg', '.png', '.webp', '.bmp')) or 'image' in key.lower()):
            image_url = val
            break
            
    if not image_url:
        image_url = task_data.get("image", "")

    if not image_url:
        raise HTTPException(status_code=400, detail="Could not find any image path or URL in task data.")

    filename = os.path.basename(image_url)

    # 3. 在数据库中查询 ImageModel，以便拿到 image_id
    session = db.Session()
    try:
        from src.db.models import ImageModel
        img = session.query(ImageModel).filter_by(filename=filename).first()
        if not img:
            raise HTTPException(status_code=404, detail=f"Image with filename '{filename}' not found in database.")
        image_id = img.id
    finally:
        db.Session.remove()

    # 4. 解析所有的标注结果
    annotations_list = payload.get("annotation", {})
    if isinstance(annotations_list, list) and annotations_list:
        annotation_record = annotations_list[0]
    elif isinstance(annotations_list, dict):
        annotation_record = annotations_list
    else:
        annotation_record = {}

    results = annotation_record.get("result", [])

    detections = []
    segmentations = []
    classifications = []
    multi_classifications = []
    captions = []
    vqa_pairs = []

    # 分离出所有的 textareas 以便支持 VQA 和 Caption
    textareas = [r for r in results if r.get("type") == "textarea"]
    questions = [t for t in textareas if t.get("from_name") == "question"]
    answers = [t for t in textareas if t.get("from_name") == "answer"]
    other_texts = [t for t in textareas if t.get("from_name") not in ("question", "answer")]

    # Q-A 配对 (VQA 标注支持)
    min_len = min(len(questions), len(answers))
    for i in range(min_len):
        q_text = questions[i]["value"]["text"][0]
        a_text = answers[i]["value"]["text"][0]
        vqa_pairs.append({
            "label": "vqa",
            "text_payload": {"question": q_text, "answer": a_text},
            "is_ai": 0,
            "confidence": 1.0
        })
    # 没有配对成功的 question/answer 统一当作 caption
    for q in questions[min_len:]:
        captions.append({
            "label": "caption",
            "text_payload": q["value"]["text"][0],
            "is_ai": 0,
            "confidence": 1.0
        })
    for a in answers[min_len:]:
        captions.append({
            "label": "caption",
            "text_payload": a["value"]["text"][0],
            "is_ai": 0,
            "confidence": 1.0
        })
    for t in other_texts:
        captions.append({
            "label": "caption",
            "text_payload": t["value"]["text"][0],
            "is_ai": 0,
            "confidence": 1.0
        })

    # 处理 choices 分类及多标签分类
    choices_results = [r for r in results if r.get("type") == "choices"]
    for c in choices_results:
        choices_list = c["value"].get("choices", [])
        if len(choices_list) == 1:
            classifications.append({
                "label": choices_list[0],
                "is_ai": 0,
                "confidence": 1.0
            })
        elif len(choices_list) > 1:
            multi_classifications.append({
                "label": ",".join(choices_list),
                "text_payload": choices_list,
                "is_ai": 0,
                "confidence": 1.0
            })

    # 处理 rectanglelabels 目标检测
    rect_results = [r for r in results if r.get("type") == "rectanglelabels"]
    for r in rect_results:
        labels = r["value"].get("rectanglelabels", [])
        label = labels[0] if labels else "object"
        box = {
            "x": r["value"].get("x"),
            "y": r["value"].get("y"),
            "width": r["value"].get("width"),
            "height": r["value"].get("height")
        }
        # 兼容原本检测框格式：[ymin, xmin, ymax, xmax] 归一化格式，这里做适当的转换
        # Label Studio 传出的是 0-100 的百分比
        x = r["value"].get("x", 0.0) / 100.0
        y = r["value"].get("y", 0.0) / 100.0
        w = r["value"].get("width", 0.0) / 100.0
        h = r["value"].get("height", 0.0) / 100.0
        box_normalized = [y, x, y + h, x + w]

        detections.append({
            "label": label,
            "box": box_normalized,
            "is_ai": 0,
            "confidence": 1.0
        })

    # 处理 polygonlabels 分割
    poly_results = [r for r in results if r.get("type") == "polygonlabels"]
    for r in poly_results:
        labels = r["value"].get("polygonlabels", [])
        label = labels[0] if labels else "object"
        # Points 同样是 0-100 的百分比，转换成 0-1 的坐标
        pts = r["value"].get("points", [])
        pts_normalized = [[pt[0] / 100.0, pt[1] / 100.0] for pt in pts]

        segmentations.append({
            "label": label,
            "polygon": pts_normalized,
            "is_ai": 0,
            "confidence": 1.0
        })

    # 5. 聚合各类型标注数据写入数据库，利用 save_annotations 自动支持版本保存及更新图片 status 为 labeled
    all_types = {
        "detection": detections,
        "segmentation": segmentations,
        "classification": classifications,
        "multi_classification": multi_classifications,
        "caption": captions,
        "vqa": vqa_pairs
    }

    synced_types = []
    for ann_type, items in all_types.items():
        if items:
            db.save_annotations(image_id, ann_type, items)
            synced_types.append(ann_type)

    # 6. 利用 WebSocket 实时广播标注已保存事件，达成事件驱动热刷新
    if synced_types:
        try:
            from src.api.websocket_manager import WebSocketConnectionManager
            manager = WebSocketConnectionManager()
            asyncio.create_task(manager.broadcast({
                "event": "image_saved",
                "image_id": image_id,
                "annotation_type": None,
                "username": "label-studio"
            }))
        except Exception as ws_err:
            print(f"Warning: Failed to broadcast Label Studio sync event: {ws_err}")

    return {
        "status": "success",
        "image_id": image_id,
        "filename": filename,
        "synced_types": synced_types
    }


class AIPrelabelRequest(BaseModel):
    task_type: str  # 'caption', 'vqa', 'multi_classification', 'classification', 'detection'
    prompt: Optional[str] = None
    question: Optional[str] = None


@router.post("/{image_id}/ai-prelabel")
async def ai_prelabel_endpoint(image_id: int, req: AIPrelabelRequest, request: Request):
    """
    视觉多模态大模型 AI 预标注接口。
    自适应调用 OpenAI / Claude 等图文接口，自动合成 Caption、VQA 问答对和目标检测框，并实时入库与状态机联动。
    """
    config = get_config(request)
    db = get_db(request)

    # 1. 验证图片记录及物理文件
    image_info = db.get_image_by_id(image_id)
    if not image_info:
        raise HTTPException(status_code=404, detail=f"Image with ID {image_id} not found.")

    local_path = image_info["local_path"]
    if not os.path.exists(local_path):
        raise HTTPException(status_code=404, detail=f"Image file not found on disk: {local_path}")

    # 2. 实例化 API 适配器
    from src.inference.api_adapter import APIModelAdapter
    try:
        adapter = APIModelAdapter(config)
    except Exception as init_err:
        raise HTTPException(status_code=500, detail=f"Failed to initialize APIModelAdapter: {init_err}")

    # 3. 运行多模态 AI 推理
    task_type = req.task_type.lower()
    annotations = []

    try:
        if task_type == "caption":
            desc = adapter.predict_caption(local_path, custom_prompt=req.prompt)
            annotations.append({
                "label": "caption",
                "text_payload": desc,
                "is_ai": 1,
                "confidence": 0.9
            })
        elif task_type == "vqa":
            if not req.question:
                raise HTTPException(status_code=400, detail="VQA task requires 'question' parameter.")
            ans = adapter.predict_vqa(local_path, question=req.question, custom_prompt=req.prompt)
            annotations.append({
                "label": "vqa",
                "text_payload": {"question": req.question, "answer": ans},
                "is_ai": 1,
                "confidence": 0.9
            })
        elif task_type == "multi_classification":
            labels = adapter.predict_multi_classification(local_path, custom_prompt=req.prompt)
            if labels:
                annotations.append({
                    "label": ",".join(labels),
                    "text_payload": labels,
                    "is_ai": 1,
                    "confidence": 0.85
                })
        elif task_type == "classification":
            res = adapter.predict_classification(local_path)
            annotations.append({
                "label": res.get("label", "unknown"),
                "is_ai": 1,
                "confidence": res.get("confidence", 0.9)
            })
        elif task_type == "detection":
            boxes = adapter.predict_detection(local_path)
            for box_item in boxes:
                annotations.append({
                    "label": box_item["label"],
                    "box": box_item["box"],
                    "is_ai": 1,
                    "confidence": box_item["confidence"]
                })
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported AI prelabel task type: {req.task_type}")
    except Exception as infer_err:
        raise HTTPException(status_code=500, detail=f"Multimodal AI prediction failed: {infer_err}")

    # 4. 标注保存及事件分发
    if annotations:
        try:
            db.save_annotations(image_id, task_type, annotations)
        except Exception as db_err:
            raise HTTPException(status_code=500, detail=f"Failed to save AI annotations to DB: {db_err}")

        # WebSocket 广播
        try:
            from src.api.websocket_manager import WebSocketConnectionManager
            manager = WebSocketConnectionManager()
            asyncio.create_task(manager.broadcast({
                "event": "image_saved",
                "image_id": image_id,
                "annotation_type": task_type,
                "username": "ai_prelabel"
            }))
        except Exception as ws_err:
            print(f"Warning: Failed to broadcast AI prelabel save event: {ws_err}")

    return {
        "status": "success",
        "image_id": image_id,
        "task_type": task_type,
        "annotations": annotations
    }

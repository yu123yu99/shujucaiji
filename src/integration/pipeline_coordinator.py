#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
一键式数据处理标注流水线（Dataset Generation Pipeline）协调器。
串联“通用爬取 -> 图像/视频处理流水线 (DAG) -> 自动标注/大模型打标 -> 多格式数据集导出”的工作流。
"""
import os
import json
import logging
import cv2
from typing import List, Dict, Any, Optional

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.crawler.image_crawler import GeneralImageCrawler
from src.crawler.video_crawler import GeneralVideoCrawler
from src.processor.video_extractor import extract_video_frames_task
from src.processor.pipeline import DAGImageProcessingPipeline
from src.inference.api_adapter import APIModelAdapter
from src.exporter.dataset_exporter import DatasetExporter
from src.integration.pipeline_manifest import PipelineManifestRecorder

logger = logging.getLogger(__name__)

class PipelineCoordinator:
    """
    数据集生成流水线协调引擎。
    符合单一职责原则（SRP），将各子系统的核心服务融会贯通。
    所有物理配置参数全部从配置单例中读取，杜绝硬编码。
    """
    def __init__(self, config_manager: ConfigManager, db_manager: DBManager):
        self.config = config_manager
        self.db = db_manager

    def run_pipeline(
        self,
        task_id: str,
        url: str,
        media_type: str,
        max_count: Optional[int] = None,
        pipeline_configs: Optional[List[Dict[str, Any]]] = None,
        prelabel_configs: Optional[Dict[str, Any]] = None,
        export_format: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        运行一键式生成流水线。
        支持在系统后台状态字典中登记进度状态。
        """
        status_key = f"pipeline_status_{task_id}"
        manifest = PipelineManifestRecorder(
            config_manager=self.config,
            db_manager=self.db,
            task_id=task_id,
            url=url,
            media_type=media_type,
            max_count=max_count,
            pipeline_configs=pipeline_configs,
            prelabel_configs=prelabel_configs,
            export_format=export_format,
        )
        
        def update_status(
            progress: int,
            message: str,
            status: str = "processing",
            extra: dict = None,
            stage_name: str = "progress"
        ):
            payload = {
                "status": status,
                "progress": progress,
                "message": message,
                "task_id": task_id
            }
            if extra:
                payload.update(extra)
            self.db.set_system_status(status_key, json.dumps(payload, ensure_ascii=False))
            manifest.record_stage(stage_name, status, progress, message, extra)

        diagnostics_data = {}
        try:
            # 1. 爬取阶段
            update_status(10, f"开始抓取 {media_type} 资产，目标网页: {url}", stage_name="crawl")
            
            raw_dir = self.config.get("storage.raw_data_dir", "data/raw")
            local_paths = []
            
            if media_type == "image":
                if max_count:
                    orig_max = self.config.get("crawler.max_images_to_download", 50)
                    self.config.set("crawler.max_images_to_download", max_count)
                
                crawler = GeneralImageCrawler(self.config)
                crawl_res = crawler.crawl_with_diagnostics(url, save_dir=raw_dir)
                local_paths = crawl_res.get("saved_paths", [])
                diagnostics_data = crawl_res.get("diagnostics", {})
                manifest.record_raw_assets(local_paths, "image")
                
                if max_count:
                    self.config.set("crawler.max_images_to_download", orig_max)
                    
            elif media_type == "video":
                if max_count:
                    orig_max = self.config.get("crawler.max_videos_to_download", 5)
                    self.config.set("crawler.max_videos_to_download", max_count)
                    
                crawler = GeneralVideoCrawler(self.config)
                crawl_res = crawler.crawl_with_diagnostics(url, save_dir=raw_dir)
                local_video_paths = crawl_res.get("saved_paths", [])
                diagnostics_data = crawl_res.get("diagnostics", {})
                manifest.record_raw_assets(local_video_paths, "video")
                
                if max_count:
                    self.config.set("crawler.max_videos_to_download", orig_max)
                
                if not local_video_paths:
                    update_status(100, "未检测到符合条件的视频资产，流程结束。", status="completed", extra={"saved_paths": []}, stage_name="crawl")
                    manifest.complete({
                        "saved_count": 0,
                        "download_url": None,
                        "diagnostics": diagnostics_data,
                    })
                    return {"status": "completed", "saved_paths": []}
                
                # 视频分帧采样
                update_status(25, f"成功抓取到 {len(local_video_paths)} 个视频。开始解帧并采样...", stage_name="extract_frames")
                sample_rate = float(self.config.get("crawler.video_sampling.rate", 1.0))
                method = self.config.get("crawler.video_sampling.method", "fps")
                motion_threshold = float(self.config.get("crawler.video_sampling.motion_threshold", 10.0))
                max_extract_limit = int(self.config.get("crawler.video_sampling.max_extract_limit", 50))
                scene_threshold = float(self.config.get("crawler.video_sampling.scene_threshold", 0.5))
                
                for v_path in local_video_paths:
                    frames = extract_video_frames_task(
                        video_path=v_path,
                        sample_rate=sample_rate,
                        method=method,
                        motion_threshold=motion_threshold,
                        raw_dir=raw_dir,
                        max_extract_limit=max_extract_limit,
                        scene_threshold=scene_threshold
                    )
                    for f in frames:
                        local_paths.append(f["local_path"])
                manifest.record_raw_assets(local_paths, "video_frame")
            else:
                raise ValueError(f"不支持的媒体类型: {media_type}")

            if not local_paths:
                update_status(100, "未获得任何物理图片资产，流程结束。", status="completed", extra={"saved_paths": []}, stage_name="crawl")
                manifest.complete({
                    "saved_count": 0,
                    "download_url": None,
                    "diagnostics": diagnostics_data,
                })
                return {"status": "completed", "saved_paths": []}

            # 2. 图像登记入库 & 哈希指纹生成
            update_status(40, f"成功采集到 {len(local_paths)} 张图像帧。开始批量入库并计算指纹哈希...", stage_name="register")
            image_list = [{"filename": os.path.basename(path), "local_path": path} for path in local_paths]
            image_ids = self.db.add_images_batch(image_list)
            
            valid_pairs = []
            for iid, path in zip(image_ids, local_paths):
                if iid is not None:
                    valid_pairs.append((iid, path))
                    # 生成特征指纹
                    try:
                        img = cv2.imread(path)
                        if img is not None:
                            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
                            resized = cv2.resize(gray, (8, 8), interpolation=cv2.INTER_AREA)
                            avg = resized.mean()
                            hash_bits = (resized > avg).astype(int).flatten()
                            hex_str = ""
                            for idx in range(0, 64, 4):
                                nibble = hash_bits[idx:idx+4]
                                val = sum(b * (2 ** (3 - j)) for j, b in enumerate(nibble))
                                hex_str += hex(val)[2:]
                            self.db.update_image_hash(iid, hex_str)
                    except Exception as hex_err:
                        logger.warning(f"无法生成图片 ID {iid} 的指纹哈希: {hex_err}")
            manifest.record_samples(valid_pairs, "collected")

            # 3. 运行 DAG 预处理流水线
            if pipeline_configs:
                update_status(60, "开始运行配置的有向无环图 (DAG) 物理图像预处理流水线...", stage_name="processing")
                dag_pipeline = DAGImageProcessingPipeline.from_dag_config(self.config, pipeline_configs, db=self.db)
                for iid, path in valid_pairs:
                    try:
                        img = cv2.imread(path)
                        if img is not None:
                            processed = dag_pipeline.execute(img)
                            if processed is not None:
                                cv2.imwrite(path, processed)
                    except Exception as proc_err:
                        logger.error(f"DAG 流水线处理图像 {path} 发生异常: {proc_err}")
                manifest.record_stage(
                    "processing",
                    "completed",
                    70,
                    "DAG image processing stage completed.",
                    {"processed_count": len(valid_pairs)}
                )
                        
            # 4. 运行 AI 自动标注
            if prelabel_configs:
                task_type = prelabel_configs.get("task_type")
                if task_type:
                    update_status(75, f"已启用多模态大模型 AI 预打标，任务类型: {task_type}", stage_name="prelabel")
                    prompt = prelabel_configs.get("prompt")
                    question = prelabel_configs.get("question")
                    
                    adapter = APIModelAdapter(self.config)
                    for iid, path in valid_pairs:
                        try:
                            annotations = []
                            if task_type == "caption":
                                desc = adapter.predict_caption(path, custom_prompt=prompt)
                                annotations.append({
                                    "label": "caption",
                                    "text_payload": desc,
                                    "is_ai": 1,
                                    "confidence": 0.9
                                })
                            elif task_type == "vqa":
                                if not question:
                                    continue
                                ans = adapter.predict_vqa(path, question=question, custom_prompt=prompt)
                                annotations.append({
                                    "label": "vqa",
                                    "text_payload": {"question": question, "answer": ans},
                                    "is_ai": 1,
                                    "confidence": 0.9
                                })
                            elif task_type == "multi_classification":
                                labels = adapter.predict_multi_classification(path, custom_prompt=prompt)
                                if labels:
                                    annotations.append({
                                        "label": ",".join(labels),
                                        "text_payload": labels,
                                        "is_ai": 1,
                                        "confidence": 0.85
                                    })
                            elif task_type == "classification":
                                res = adapter.predict_classification(path)
                                annotations.append({
                                    "label": res.get("label", "unknown"),
                                    "is_ai": 1,
                                    "confidence": res.get("confidence", 0.9)
                                })
                            elif task_type == "detection":
                                boxes = adapter.predict_detection(path)
                                for box_item in boxes:
                                    annotations.append({
                                        "label": box_item["label"],
                                        "box": box_item["box"],
                                        "is_ai": 1,
                                        "confidence": box_item["confidence"]
                                    })
                                    
                            if annotations:
                                self.db.save_annotations(iid, task_type, annotations)
                                self.db.update_image_status(iid, 'labeled')
                                manifest.mark_sample_labeled(iid, len(annotations))
                        except Exception as label_err:
                            logger.error(f"图像预标注 ID {iid} 失败: {label_err}")

            # 5. 打包导出
            zip_download_url = None
            if export_format:
                update_status(90, f"开始将已标注数据集一键打包为 {export_format.upper()} 格式...", stage_name="export")
                exporter = DatasetExporter(self.config, self.db)
                zip_path = exporter.export_dataset(export_format)
                if zip_path and os.path.exists(zip_path):
                    download_filename = f"{export_format.lower()}_dataset.zip"
                    zip_download_url = f"/api/export-dataset/download?task_id={task_id}"
                    manifest.record_export(export_format.lower(), zip_path, zip_download_url)
                    
                    # 注册原本一键下载接口依赖的状态
                    export_status_key = f"export_status_{task_id}"
                    self.db.set_system_status(export_status_key, json.dumps({
                        "status": "completed",
                        "progress": 100,
                        "message": "Export completed.",
                        "zip_path": zip_path,
                        "filename": download_filename
                    }, ensure_ascii=False))
                    
            update_status(
                100,
                "一键式数据集生成流水线成功执行完毕！",
                status="completed",
                extra={
                    "saved_count": len(valid_pairs),
                    "download_url": zip_download_url,
                    "diagnostics": diagnostics_data
                },
                stage_name="complete"
            )
            result = {
                "status": "completed",
                "saved_count": len(valid_pairs),
                "download_url": zip_download_url,
                "diagnostics": diagnostics_data
            }
            manifest.complete({
                "saved_count": len(valid_pairs),
                "download_url": zip_download_url,
                "diagnostics": diagnostics_data,
            })
            return result

        except Exception as e:
            logger.exception(f"一键式数据集流水线异常终止: {e}")
            update_status(0, f"流水线终止失败: {str(e)}", status="failed", stage_name="failed")
            manifest.fail(str(e))
            return {"status": "failed", "detail": str(e)}

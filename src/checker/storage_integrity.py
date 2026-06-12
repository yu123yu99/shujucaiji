import os
from typing import Any, Dict, List

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager


class StorageIntegrityChecker:
    """Scan and repair database media records whose local files are gone."""

    def __init__(self, config: ConfigManager, db: DBManager | None = None):
        self.config = config
        self.db = db or DBManager(config)

    def _missing_image_records(self) -> tuple[List[Dict[str, Any]], int]:
        images = self.db.get_all_images()
        missing_images: List[Dict[str, Any]] = []
        for image in images:
            local_path = image.get("local_path") or ""
            absolute_path = os.path.abspath(local_path)
            if not os.path.exists(absolute_path):
                missing_images.append({
                    "id": image.get("id"),
                    "filename": image.get("filename"),
                    "status": image.get("status"),
                    "local_path": local_path,
                    "absolute_path": absolute_path,
                })
        return missing_images, len(images)

    def scan_missing_image_records(self) -> Dict[str, Any]:
        missing_images, total_images = self._missing_image_records()
        report_limit = int(self.config.get("storage.integrity.report_limit"))
        return {
            "status": "success",
            "total_images": total_images,
            "missing_count": len(missing_images),
            "missing_images": missing_images[:report_limit],
            "truncated": len(missing_images) > report_limit,
        }

    def cleanup_missing_image_records(self) -> Dict[str, Any]:
        missing_images, _ = self._missing_image_records()
        missing_ids = sorted([
            int(item["id"])
            for item in missing_images
            if item.get("id") is not None
        ])

        if not missing_ids:
            return {
                "status": "success",
                "deleted_count": 0,
                "deleted_image_ids": [],
            }

        with self.db.session_scope() as session:
            from src.db.models import (
                AnnotationLockModel,
                AnnotationModel,
                ImageModel,
                LidarAnnotationModel,
            )

            session.query(AnnotationLockModel).filter(
                AnnotationLockModel.image_id.in_(missing_ids)
            ).delete(synchronize_session=False)
            session.query(AnnotationModel).filter(
                AnnotationModel.image_id.in_(missing_ids)
            ).delete(synchronize_session=False)
            session.query(LidarAnnotationModel).filter(
                LidarAnnotationModel.image_id.in_(missing_ids)
            ).delete(synchronize_session=False)
            deleted_count = session.query(ImageModel).filter(
                ImageModel.id.in_(missing_ids)
            ).delete(synchronize_session=False)

        return {
            "status": "success",
            "deleted_count": deleted_count,
            "deleted_image_ids": missing_ids,
        }

    def _missing_video_records(
        self,
    ) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]], int]:
        tasks = self.db.get_all_video_tasks()
        missing_sources: List[Dict[str, Any]] = []
        missing_processed: List[Dict[str, Any]] = []

        for task in tasks:
            source_path = task.get("video_path") or ""
            processed_path = task.get("processed_video_path") or ""
            source_absolute = os.path.abspath(source_path)
            processed_absolute = os.path.abspath(processed_path) if processed_path else ""

            if not source_path or not os.path.exists(source_absolute):
                missing_sources.append({
                    **task,
                    "absolute_path": source_absolute,
                })

            if task.get("status") == "completed" and (
                not processed_path or not os.path.exists(processed_absolute)
            ):
                missing_processed.append({
                    **task,
                    "absolute_path": processed_absolute,
                })

        return missing_sources, missing_processed, len(tasks)

    def scan_missing_video_records(self) -> Dict[str, Any]:
        missing_sources, missing_processed, total_tasks = self._missing_video_records()
        report_limit = int(self.config.get("storage.integrity.report_limit"))
        return {
            "status": "success",
            "total_video_tasks": total_tasks,
            "missing_source_count": len(missing_sources),
            "missing_processed_count": len(missing_processed),
            "missing_source_tasks": missing_sources[:report_limit],
            "missing_processed_tasks": missing_processed[:report_limit],
            "truncated": (
                len(missing_sources) > report_limit
                or len(missing_processed) > report_limit
            ),
        }

    def cleanup_missing_video_records(self) -> Dict[str, Any]:
        missing_sources, missing_processed, _ = self._missing_video_records()
        deleted_task_ids = sorted([
            str(item["task_id"])
            for item in missing_sources
            if item.get("task_id")
        ])
        deleted_set = set(deleted_task_ids)
        repaired_task_ids = sorted([
            str(item["task_id"])
            for item in missing_processed
            if item.get("task_id") and str(item["task_id"]) not in deleted_set
        ])

        if deleted_task_ids or repaired_task_ids:
            with self.db.session_scope() as session:
                from src.db.models import VideoTaskModel

                if deleted_task_ids:
                    session.query(VideoTaskModel).filter(
                        VideoTaskModel.task_id.in_(deleted_task_ids)
                    ).delete(synchronize_session=False)
                if repaired_task_ids:
                    session.query(VideoTaskModel).filter(
                        VideoTaskModel.task_id.in_(repaired_task_ids)
                    ).update(
                        {
                            VideoTaskModel.status: "failed",
                            VideoTaskModel.message: (
                                "Processed video artifact is missing; task requires reprocessing."
                            ),
                            VideoTaskModel.processed_video_path: None,
                        },
                        synchronize_session=False,
                    )

        return {
            "status": "success",
            "deleted_count": len(deleted_task_ids),
            "repaired_count": len(repaired_task_ids),
            "deleted_task_ids": deleted_task_ids,
            "repaired_task_ids": repaired_task_ids,
        }

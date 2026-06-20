import json
import os
import re
import shutil
import zipfile
from collections import Counter

from src.exporter.base_exporter import BaseDatasetExporter


_SAFE_COMPONENT_PATTERN = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_path_component(value: str, fallback: str) -> str:
    cleaned = _SAFE_COMPONENT_PATTERN.sub("_", value.strip()).strip("._-")
    return cleaned or fallback


def _export_filename(image_id: int, filename: str) -> str:
    basename = os.path.basename(filename or f"image_{image_id}")
    stem, ext = os.path.splitext(basename)
    safe_stem = _safe_path_component(stem, f"image_{image_id}")
    safe_ext = _safe_path_component(ext.lstrip("."), "jpg")
    return f"{image_id}_{safe_stem}.{safe_ext}"


class ImagenetDatasetExporter(BaseDatasetExporter):
    """Export image-level classification annotations in ImageNet folder layout."""

    def export(self) -> str:
        temp_dir = self._make_temp_export_dir("imagenet")
        imagenet_dir = os.path.join(temp_dir, "imagenet_export")
        train_dir = os.path.join(imagenet_dir, "train")
        os.makedirs(train_dir, exist_ok=True)

        label_to_dir = {}
        used_dirs = set()
        records = []
        class_counts = Counter()

        try:
            for image_info in self.db.get_all_images():
                image_id = image_info["id"]
                local_path = image_info.get("local_path")
                if not local_path or not os.path.exists(local_path):
                    continue

                latest_history = self.db.get_annotation_history(image_id, "classification")
                if not latest_history:
                    continue

                annotations = latest_history[0].get("annotations", [])
                labels = [
                    str(annotation.get("label", "")).strip()
                    for annotation in annotations
                    if annotation.get("label")
                ]
                if not labels:
                    continue

                for label in labels:
                    class_dir_name = self._class_dir_for_label(label, label_to_dir, used_dirs)
                    class_dir = os.path.join(train_dir, class_dir_name)
                    os.makedirs(class_dir, exist_ok=True)

                    exported_name = _export_filename(image_id, image_info.get("filename", ""))
                    target_path = os.path.join(class_dir, exported_name)
                    shutil.copy2(local_path, target_path)

                    archive_path = f"train/{class_dir_name}/{exported_name}"
                    records.append({
                        "image_id": image_id,
                        "filename": image_info.get("filename", ""),
                        "label": label,
                        "class_dir": class_dir_name,
                        "archive_path": archive_path,
                    })
                    class_counts[label] += 1

            self._write_class_index(imagenet_dir, label_to_dir, class_counts, records)

            with self._atomic_export_zip_paths("imagenet") as (
                temp_zip_path,
                zip_path,
            ):
                with zipfile.ZipFile(temp_zip_path, "w", zipfile.ZIP_DEFLATED) as zip_file:
                    for root, _, files in os.walk(imagenet_dir):
                        for filename in files:
                            file_path = os.path.join(root, filename)
                            rel_path = os.path.relpath(file_path, imagenet_dir)
                            zip_file.write(file_path, rel_path.replace(os.sep, "/"))
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

        return zip_path

    def _class_dir_for_label(self, label: str, label_to_dir: dict, used_dirs: set) -> str:
        if label in label_to_dir:
            return label_to_dir[label]

        base_name = _safe_path_component(label, "class")
        candidate = base_name
        suffix = 2
        while candidate in used_dirs:
            candidate = f"{base_name}_{suffix}"
            suffix += 1

        label_to_dir[label] = candidate
        used_dirs.add(candidate)
        return candidate

    def _write_class_index(
        self,
        imagenet_dir: str,
        label_to_dir: dict,
        class_counts: Counter,
        records: list,
    ) -> None:
        sorted_classes = sorted(label_to_dir.items(), key=lambda item: item[1])

        with open(os.path.join(imagenet_dir, "classes.txt"), "w", encoding="utf-8") as class_file:
            for label, class_dir in sorted_classes:
                class_file.write(f"{class_dir}\t{label}\n")

        metadata = {
            "format": "imagenet",
            "split": "train",
            "class_count": len(sorted_classes),
            "item_count": len(records),
            "classes": [
                {
                    "label": label,
                    "class_dir": class_dir,
                    "count": class_counts[label],
                }
                for label, class_dir in sorted_classes
            ],
            "items": records,
        }

        with open(os.path.join(imagenet_dir, "metadata.json"), "w", encoding="utf-8") as meta_file:
            json.dump(metadata, meta_file, ensure_ascii=False, indent=2)

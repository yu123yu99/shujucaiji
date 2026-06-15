import os
import json
import time
import pytest
from src.config.config_manager import ConfigManager
from src.checker.healer import SystemAutoHealer

def test_model_archive_version_cleanup(tmp_path):
    # 1. 物理配置隔离的归档目录
    archive_dir = tmp_path / "models" / "archive"
    archive_dir.mkdir(parents=True)

    config = ConfigManager()
    orig_archive_dir = config.get("training.model_archive.archive_dir")
    orig_max_keep = config.get("training.model_archive.max_keep_versions")

    config.set("training.model_archive.archive_dir", str(archive_dir))
    config.set("training.model_archive.max_keep_versions", 3)
    config.set("training.model_archive.enabled", True)

    # 2. 手动创建 5 个版本，时间戳依次递增 (v1 -> v5)
    created_files = []
    try:
        now = time.time()
        for i in range(1, 6):
            task_id = f"task_{i}"
            timestamp = now + i * 10  # v5 是最新的

            pth_file = archive_dir / f"finetuned_model_{task_id}.pth"
            onnx_file = archive_dir / f"finetuned_model_{task_id}_quant.onnx"
            card_file = archive_dir / f"model_card_{task_id}.json"

            # 物理写入伪造权重
            pth_file.write_bytes(b"pth_content")
            onnx_file.write_bytes(b"onnx_content")

            # 写入模型卡 JSON
            card_data = {
                "task_id": task_id,
                "task_type": "classification",
                "backbone": "resnet18",
                "save_path": str(pth_file),
                "onnx_path": str(onnx_file),
                "timestamp": timestamp,
                "created_at": f"2026-06-15 12:00:0{i}"
            }
            with open(card_file, "w", encoding="utf-8") as f:
                json.dump(card_data, f)

            created_files.append((task_id, pth_file, onnx_file, card_file))

        # 3. 运行 Healer 定时清理
        healer = SystemAutoHealer(config)
        res = healer.heal_expired_model_archives()

        assert res["status"] == "SUCCESS"
        assert res["cleaned_count"] == 6 # 2个过期的版本，每个版本对应3个文件（pth, onnx, json），2*3 = 6 物理删除
        assert set(res["deleted_versions"]) == {"task_1", "task_2"} # 淘汰了最老的两个版本

        # 验证保留的新版本依然存在
        for task_id, pth, onnx, card in created_files:
            if task_id in ("task_3", "task_4", "task_5"):
                assert pth.exists()
                assert onnx.exists()
                assert card.exists()
            else:
                assert not pth.exists()
                assert not onnx.exists()
                assert not card.exists()

    finally:
        # 恢复原配置
        config.set("training.model_archive.archive_dir", orig_archive_dir)
        config.set("training.model_archive.max_keep_versions", orig_max_keep)

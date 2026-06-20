from __future__ import annotations

from src.assets.catalog import AssetValidationError
from src.assets.local_executors.audio import WavNormalizeExecutor
from src.assets.local_executors.contracts import LocalExecutor
from src.assets.local_executors.document import DocumentTextExtractExecutor
from src.assets.local_executors.pointcloud import PointcloudNormalizeExecutor
from src.assets.local_executors.table import TableNormalizeExecutor
from src.assets.local_executors.text import TextNormalizeExecutor
from src.assets.local_executors.video import VideoNormalizeExecutor
from src.assets.local_executors.video_keyframes import VideoKeyframeExtractExecutor


class LocalExecutorRegistry:
    def __init__(self):
        self._executors: dict[str, LocalExecutor] = {
            "wav_normalize": WavNormalizeExecutor(),
            "text_normalize": TextNormalizeExecutor(),
            "table_normalize": TableNormalizeExecutor(),
            "document_text_extract": DocumentTextExtractExecutor(),
            "pointcloud_normalize": PointcloudNormalizeExecutor(),
            "video_normalize": VideoNormalizeExecutor(),
            "video_keyframe_extract": VideoKeyframeExtractExecutor(),
        }

    def create(self, kind: str) -> LocalExecutor:
        executor = self._executors.get(kind)
        if not executor:
            raise AssetValidationError(
                f"Unsupported local processing executor kind '{kind}'."
            )
        return executor

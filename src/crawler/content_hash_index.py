import hashlib
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from typing import Any


_INDEX_LOCK = threading.RLock()


class ContentHashIndex:
    def __init__(self, config):
        self.enabled = bool(config.get("crawler.content_hash_dedup.enabled"))
        self.chunk_size = int(config.get("crawler.content_hash_dedup.chunk_size_bytes"))
        self.index_path = config.get("crawler.content_hash_index_path")
        if self.enabled and not self.index_path:
            raise ValueError("crawler.content_hash_index_path is required when content hash deduplication is enabled.")
        if self.enabled and self.chunk_size <= 0:
            raise ValueError("crawler.content_hash_dedup.chunk_size_bytes must be greater than zero.")

    def register_download(self, local_path: str, *, media_type: str) -> dict[str, Any]:
        resolved_path = os.path.abspath(local_path)
        if not self.enabled:
            return {
                "local_path": resolved_path,
                "content_hash": None,
                "duplicate_content": False,
                "duplicate_of": None,
            }
        if not os.path.isfile(resolved_path):
            raise FileNotFoundError(resolved_path)

        content_hash = self._sha256(resolved_path)
        size_bytes = os.path.getsize(resolved_path)
        with _INDEX_LOCK:
            index = self._load_index()
            existing = index["assets"].get(content_hash)
            existing_path = os.path.abspath(existing["local_path"]) if existing else None

            if existing_path and os.path.isfile(existing_path):
                duplicate = os.path.normcase(existing_path) != os.path.normcase(resolved_path)
                if duplicate:
                    os.remove(resolved_path)
                return {
                    "local_path": existing_path,
                    "content_hash": content_hash,
                    "duplicate_content": duplicate,
                    "duplicate_of": existing_path if duplicate else None,
                    "size_bytes": size_bytes,
                }

            index["assets"][content_hash] = {
                "local_path": resolved_path,
                "media_type": media_type,
                "size_bytes": size_bytes,
                "registered_at": datetime.now(timezone.utc).isoformat(),
            }
            self._save_index(index)

        return {
            "local_path": resolved_path,
            "content_hash": content_hash,
            "duplicate_content": False,
            "duplicate_of": None,
            "size_bytes": size_bytes,
        }

    def _sha256(self, local_path: str) -> str:
        digest = hashlib.sha256()
        with open(local_path, "rb") as handle:
            while True:
                chunk = handle.read(self.chunk_size)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    def _load_index(self) -> dict[str, Any]:
        resolved_index_path = os.path.abspath(self.index_path)
        if not os.path.isfile(resolved_index_path):
            return {"schema_version": 1, "assets": {}}
        try:
            with open(resolved_index_path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, json.JSONDecodeError):
            return {"schema_version": 1, "assets": {}}
        assets = payload.get("assets")
        if not isinstance(assets, dict):
            assets = {}
        return {"schema_version": 1, "assets": assets}

    def _save_index(self, index: dict[str, Any]) -> None:
        resolved_index_path = os.path.abspath(self.index_path)
        index_dir = os.path.dirname(resolved_index_path)
        os.makedirs(index_dir, exist_ok=True)
        temp_path = f"{resolved_index_path}.{uuid.uuid4().hex}.tmp"
        try:
            with open(temp_path, "w", encoding="utf-8") as handle:
                json.dump(index, handle, ensure_ascii=False, indent=2)
            os.replace(temp_path, resolved_index_path)
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

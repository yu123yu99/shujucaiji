import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from typing import Any


class CrawlManifestWriter:
    def __init__(self, config):
        self.config = config

    def write(
        self,
        *,
        media_type: str,
        source_page_url: str,
        request_options: dict[str, Any],
        assets: list[dict[str, Any]],
        diagnostics: dict[str, Any],
    ) -> str:
        manifest_dir = self._resolve_manifest_dir()
        os.makedirs(manifest_dir, exist_ok=True)

        created_at = datetime.now(timezone.utc).isoformat()
        payload = {
            "schema_version": 1,
            "created_at": created_at,
            "media_type": media_type,
            "source_page_url": source_page_url,
            "request": request_options,
            "assets": assets,
            "diagnostics": diagnostics,
        }

        manifest_path = os.path.join(
            manifest_dir,
            self._build_manifest_filename(media_type, source_page_url, created_at),
        )
        with open(manifest_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, default=str)
        return manifest_path

    def _resolve_manifest_dir(self) -> str:
        reports_dir = self.config.get("storage.reports_dir")
        if not reports_dir:
            raise ValueError("storage.reports_dir is required for crawler provenance manifests.")
        subdir = self.config.get("crawler.provenance_manifest_subdir")
        if not subdir:
            raise ValueError("crawler.provenance_manifest_subdir is required for crawler provenance manifests.")
        return os.path.abspath(os.path.join(reports_dir, subdir))

    @staticmethod
    def _build_manifest_filename(media_type: str, source_page_url: str, created_at: str) -> str:
        url_hash = hashlib.sha256(source_page_url.encode("utf-8")).hexdigest()[:12]
        timestamp = created_at.replace(":", "").replace("-", "").split(".")[0]
        run_id = uuid.uuid4().hex[:12]
        safe_media_type = "".join(ch for ch in media_type if ch.isalnum() or ch in ("_", "-"))
        return f"crawl_{safe_media_type}_{timestamp}_{url_hash}_{run_id}.json"

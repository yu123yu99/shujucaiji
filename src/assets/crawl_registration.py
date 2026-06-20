from __future__ import annotations

import os
from copy import deepcopy
from typing import Any, Dict, Optional

from src.assets.catalog import AssetCatalogService


class CrawlAssetRegistrationService:
    """Register downloaded crawler outputs in the generic asset catalog."""

    def __init__(self, config, db):
        self.config = config
        self.db = db
        self.catalog = AssetCatalogService(config, db)

    def register(
        self,
        *,
        media_type: str,
        source_page_url: str,
        assets: list[Dict[str, Any]],
        workspace_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not bool(self._required_config("crawler.asset_catalog.auto_register")):
            return {
                "enabled": False,
                "registered_count": 0,
                "linked_count": 0,
                "asset_ids": [],
                "workspace_id": workspace_id,
            }

        modality_by_media_type = self._required_config(
            "crawler.asset_catalog.modality_by_media_type"
        )
        normalized_media_type = str(media_type or "").strip().lower()
        modality = str(
            (modality_by_media_type or {}).get(normalized_media_type) or ""
        ).strip()
        if not modality:
            raise ValueError(
                f"No generic asset modality is configured for crawler media type "
                f"'{normalized_media_type or 'empty'}'."
            )

        source_type = str(
            self._required_config("crawler.asset_catalog.source_type")
        ).strip()
        asset_ids: list[str] = []
        linked_count = 0
        for crawl_asset in assets:
            local_path = str(crawl_asset.get("local_path") or "").strip()
            if not local_path:
                continue
            catalog_asset = self.catalog.register_asset(
                {
                    "name": os.path.basename(local_path),
                    "uri": local_path,
                    "modality": modality,
                    "source_type": source_type,
                    "source_ref": source_page_url,
                    "workspace_id": workspace_id,
                    "checksum": crawl_asset.get("content_hash"),
                    "metadata": {
                        "crawler": {
                            "media_type": normalized_media_type,
                            "source_page_url": source_page_url,
                            "source_url": crawl_asset.get("source_url"),
                            "duplicate_content": bool(
                                crawl_asset.get("duplicate_content")
                            ),
                            "duplicate_of": crawl_asset.get("duplicate_of"),
                            "source_governance": deepcopy(
                                crawl_asset.get("source_governance") or {}
                            ),
                        }
                    },
                }
            )
            generic_asset_id = str(catalog_asset["asset_id"])
            crawl_asset["generic_asset_id"] = generic_asset_id
            linked_count += 1
            if generic_asset_id not in asset_ids:
                asset_ids.append(generic_asset_id)

        return {
            "enabled": True,
            "registered_count": len(asset_ids),
            "linked_count": linked_count,
            "asset_ids": asset_ids,
            "workspace_id": workspace_id,
        }

    def _required_config(self, key: str) -> Any:
        value = self.config.get(key)
        if value is None:
            raise RuntimeError(f"Missing required configuration: {key}")
        return value

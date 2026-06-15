import os
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from typing import Optional
from src.api.dependencies import get_config, get_db
from src.crawler.image_crawler import GeneralImageCrawler
from src.crawler.manifest import CrawlManifestWriter
from src.crawler.request_config import RequestScopedConfig
from src.crawler.video_crawler import GeneralVideoCrawler

router = APIRouter()

# --- 请求数据模型（Pydantic 验证） ---
class BrowserFallbackOptions(BaseModel):
    enabled: Optional[bool] = None
    timeout_ms: Optional[int] = None
    wait_until: Optional[str] = None
    scroll_steps: Optional[int] = None
    scroll_pause_ms: Optional[int] = None
    stealth_mode: Optional[bool] = None


class PaginationOptions(BaseModel):
    enabled: Optional[bool] = None
    max_pages: Optional[int] = None


class CrawlRequest(BaseModel):
    url: str
    browser_fallback: Optional[BrowserFallbackOptions] = None
    pagination: Optional[PaginationOptions] = None
    cookies: Optional[list[dict]] = None
    dom_selectors: Optional[list[str]] = None


class CrawlVideoRequest(CrawlRequest):
    pass
# --- 辅助方法 ---
# --- 接口实现 ---

def _run_crawler_with_diagnostics(crawler, url: str) -> dict:
    if hasattr(crawler, "crawl_with_diagnostics"):
        return crawler.crawl_with_diagnostics(url)
    saved_paths = crawler.crawl(url)
    return {
        "saved_paths": saved_paths,
        "diagnostics": {
            "status": "success" if saved_paths else "empty",
            "stage": "download" if saved_paths else "extract",
            "message": f"Downloaded {len(saved_paths)} asset(s)." if saved_paths else "No downloadable assets were found.",
            "saved_count": len(saved_paths),
        },
    }


def _build_crawler_config(
    base_config,
    browser_fallback: BrowserFallbackOptions | None,
    pagination: PaginationOptions | None = None,
    cookies: list[dict] | None = None,
    dom_selectors: list[str] | None = None,
):
    overrides = {}
    if browser_fallback:
        fb_field_to_config_key = {
            "enabled": "crawler.browser_fallback.enabled",
            "timeout_ms": "crawler.browser_fallback.timeout_ms",
            "wait_until": "crawler.browser_fallback.wait_until",
            "scroll_steps": "crawler.browser_fallback.scroll_steps",
            "scroll_pause_ms": "crawler.browser_fallback.scroll_pause_ms",
            "stealth_mode": "crawler.browser_fallback.stealth_mode",
        }
        for field_name, config_key in fb_field_to_config_key.items():
            val = getattr(browser_fallback, field_name, None)
            if val is not None:
                overrides[config_key] = val

    if pagination:
        pag_field_to_config_key = {
            "enabled": "crawler.pagination.enabled",
            "max_pages": "crawler.pagination.max_pages",
        }
        for field_name, config_key in pag_field_to_config_key.items():
            val = getattr(pagination, field_name, None)
            if val is not None:
                overrides[config_key] = val

    if cookies is not None:
        overrides["crawler.request_cookies"] = cookies
    if dom_selectors is not None:
        overrides["crawler.request_dom_selectors"] = dom_selectors

    if not overrides:
        return base_config
    return RequestScopedConfig(base_config, overrides)


def _raise_for_blocked_crawl(result: dict) -> None:
    diagnostics = result.get("diagnostics", {})
    if diagnostics.get("status") == "blocked":
        raise HTTPException(
            status_code=400,
            detail={
                "message": diagnostics.get("message") or "Crawler request was blocked by policy.",
                "diagnostics": diagnostics,
            },
        )


def _copy_crawl_assets(crawl_result: dict) -> list:
    return [
        dict(asset)
        for asset in crawl_result.get("assets", [])
        if asset.get("local_path")
    ]


def _attach_asset_identifier(assets: list, local_path: str, field_name: str, identifier) -> None:
    for asset in assets:
        if asset.get("local_path") == local_path:
            asset[field_name] = identifier


def _ordered_assets_for_saved_paths(saved_paths: list, assets: list) -> list:
    if assets:
        path_order = {path: index for index, path in enumerate(saved_paths)}
        return sorted(
            assets,
            key=lambda asset: path_order.get(asset.get("local_path"), len(path_order)),
        )
    return [{"local_path": path} for path in saved_paths]


def _model_to_dict(model) -> dict:
    if not model:
        return {}
    if hasattr(model, "model_dump"):
        return model.model_dump(exclude_none=True)
    return model.dict(exclude_none=True)


def _build_manifest_request_options(
    browser_fallback: BrowserFallbackOptions | None,
    pagination: PaginationOptions | None = None,
) -> dict:
    return {
        "browser_fallback": _model_to_dict(browser_fallback),
        "pagination": _model_to_dict(pagination),
    }


def _write_crawl_manifest(
    config,
    *,
    media_type: str,
    source_page_url: str,
    browser_fallback: BrowserFallbackOptions | None,
    pagination: PaginationOptions | None = None,
    assets: list,
    diagnostics: dict,
) -> str:
    return CrawlManifestWriter(config).write(
        media_type=media_type,
        source_page_url=source_page_url,
        request_options=_build_manifest_request_options(browser_fallback, pagination),
        assets=assets,
        diagnostics=diagnostics,
    )


@router.post("/crawl")
async def crawl_images(req: CrawlRequest, request: Request):
    """
    即时网页图片爬虫接口
    """
    config = get_config(request)
    db = get_db(request)

    crawler = GeneralImageCrawler(_build_crawler_config(config, req.browser_fallback, req.pagination, req.cookies, req.dom_selectors))
    try:
        # 爬取并保存
        crawl_result = _run_crawler_with_diagnostics(crawler, req.url)
        _raise_for_blocked_crawl(crawl_result)
        saved_paths = crawl_result["saved_paths"]
        assets = _copy_crawl_assets(crawl_result)

        # 入库
        imported_count = 0
        last_image_id = None
        for path in saved_paths:
            filename = os.path.basename(path)
            image_id = db.add_image(filename, path)
            if image_id != -1:
                imported_count += 1
                last_image_id = image_id
                _attach_asset_identifier(assets, path, "image_id", image_id)

        # 实时广播有新图片加入 (利用 image_saved 事件触发前端热刷新，达成零高频轮询的纯事件驱动)
        if imported_count > 0 and last_image_id is not None:
            try:
                from src.api.websocket_manager import WebSocketConnectionManager
                import asyncio
                manager = WebSocketConnectionManager()
                asyncio.create_task(manager.broadcast({
                    "event": "image_saved",
                    "image_id": last_image_id,
                    "annotation_type": None,
                    "username": "crawler"
                }))
            except Exception as ws_err:
                print(f"Warning: Failed to broadcast crawl import: {ws_err}")

        ordered_assets = _ordered_assets_for_saved_paths(saved_paths, assets)
        manifest_path = _write_crawl_manifest(
            config,
            media_type="image",
            source_page_url=req.url,
            browser_fallback=req.browser_fallback,
            pagination=req.pagination,
            assets=ordered_assets,
            diagnostics=crawl_result.get("diagnostics", {}),
        )

        return {
            "status": "success",
            "crawled_count": len(saved_paths),
            "imported_count": imported_count,
            "assets": ordered_assets,
            "diagnostics": crawl_result.get("diagnostics", {}),
            "manifest_path": manifest_path,
        }
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Crawl task failed: {str(e)}")


@router.post("/crawl-video")
async def crawl_videos(req: CrawlVideoRequest, request: Request):
    """
    网页视频爬虫接口
    """
    config = get_config(request)
    db = get_db(request)
    crawler = GeneralVideoCrawler(_build_crawler_config(config, req.browser_fallback, req.pagination, req.cookies, req.dom_selectors))
    try:
        # 爬取并保存
        crawl_result = _run_crawler_with_diagnostics(crawler, req.url)
        _raise_for_blocked_crawl(crawl_result)
        saved_paths = crawl_result["saved_paths"]

        # 将已成功爬取下载的视频持久化至数据库中
        assets = _copy_crawl_assets(crawl_result)
        imported_count = 0
        for path in saved_paths:
            import uuid
            # 用随机 UUID 作为任务识别 ID
            task_id = f"crawl_{uuid.uuid4().hex[:16]}"
            session = db.Session()
            try:
                from src.db.models import VideoTaskModel
                # 查重，以防路径重复录入
                existing = session.query(VideoTaskModel).filter_by(video_path=path).first()
                if not existing:
                    new_task = VideoTaskModel(
                        task_id=task_id,
                        video_path=path,
                        status='completed',
                        progress=100,
                        message=f"Downloaded from crawler: {req.url}"
                    )
                    session.add(new_task)
                    session.commit()
                    imported_count += 1
                    _attach_asset_identifier(assets, path, "video_task_id", task_id)
                else:
                    _attach_asset_identifier(assets, path, "video_task_id", existing.task_id)
            except Exception as db_err:
                session.rollback()
                print(f"Error persisting crawled video to database: {db_err}")
            finally:
                db.Session.remove()

        ordered_assets = _ordered_assets_for_saved_paths(saved_paths, assets)
        manifest_path = _write_crawl_manifest(
            config,
            media_type="video",
            source_page_url=req.url,
            browser_fallback=req.browser_fallback,
            pagination=req.pagination,
            assets=ordered_assets,
            diagnostics=crawl_result.get("diagnostics", {}),
        )

        return {
            "status": "success",
            "crawled_count": len(saved_paths),
            "imported_count": imported_count,
            "saved_paths": saved_paths,
            "assets": ordered_assets,
            "diagnostics": crawl_result.get("diagnostics", {}),
            "manifest_path": manifest_path,
        }
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Crawl video task failed: {str(e)}")

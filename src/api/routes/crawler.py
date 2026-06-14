import os
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from src.api.dependencies import get_config, get_db
from src.crawler.image_crawler import GeneralImageCrawler
from src.crawler.video_crawler import GeneralVideoCrawler

router = APIRouter()

# --- 请求数据模型（Pydantic 验证） ---
class CrawlRequest(BaseModel):
    url: str

class CrawlVideoRequest(BaseModel):
    url: str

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


@router.post("/crawl")
async def crawl_images(req: CrawlRequest, request: Request):
    """
    即时网页图片爬虫接口
    """
    config = get_config(request)
    db = get_db(request)

    crawler = GeneralImageCrawler(config)
    try:
        # 爬取并保存
        crawl_result = _run_crawler_with_diagnostics(crawler, req.url)
        _raise_for_blocked_crawl(crawl_result)
        saved_paths = crawl_result["saved_paths"]

        # 入库
        imported_count = 0
        last_image_id = None
        for path in saved_paths:
            filename = os.path.basename(path)
            image_id = db.add_image(filename, path)
            if image_id != -1:
                imported_count += 1
                last_image_id = image_id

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

        return {
            "status": "success",
            "crawled_count": len(saved_paths),
            "imported_count": imported_count,
            "diagnostics": crawl_result.get("diagnostics", {}),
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
    crawler = GeneralVideoCrawler(config)
    try:
        crawl_result = _run_crawler_with_diagnostics(crawler, req.url)
        _raise_for_blocked_crawl(crawl_result)
        saved_paths = crawl_result["saved_paths"]

        # 将已成功爬取下载的视频持久化至数据库中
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
            except Exception as db_err:
                session.rollback()
                print(f"Error persisting crawled video to database: {db_err}")
            finally:
                db.Session.remove()

        return {
            "status": "success",
            "crawled_count": len(saved_paths),
            "imported_count": imported_count,
            "saved_paths": saved_paths,
            "diagnostics": crawl_result.get("diagnostics", {}),
        }
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Crawl video task failed: {str(e)}")

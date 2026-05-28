import os
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.crawler.image_crawler import GeneralImageCrawler
from src.crawler.video_crawler import GeneralVideoCrawler

router = APIRouter()

# --- 请求数据模型（Pydantic 验证） ---
class CrawlRequest(BaseModel):
    url: str

class CrawlVideoRequest(BaseModel):
    url: str

# --- 辅助方法 ---
def get_db(request: Request) -> DBManager:
    return request.app.state.db

def get_config(request: Request) -> ConfigManager:
    return request.app.state.config

# --- 接口实现 ---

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
        saved_paths = crawler.crawl(req.url)
        
        # 入库
        imported_count = 0
        for path in saved_paths:
            filename = os.path.basename(path)
            image_id = db.add_image(filename, path)
            if image_id != -1:
                imported_count += 1
                
        return {"status": "success", "crawled_count": len(saved_paths), "imported_count": imported_count}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Crawl task failed: {str(e)}")


@router.post("/crawl-video")
async def crawl_videos(req: CrawlVideoRequest, request: Request):
    """
    网页视频爬虫接口
    """
    config = get_config(request)
    crawler = GeneralVideoCrawler(config)
    try:
        saved_paths = crawler.crawl(req.url)
        return {"status": "success", "crawled_count": len(saved_paths), "saved_paths": saved_paths}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Crawl video task failed: {str(e)}")

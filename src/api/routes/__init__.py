from fastapi import APIRouter
from .crawler import router as crawler_router
from .image import router as image_router
from .video import router as video_router
from .finetune import router as finetune_router
from .config import router as config_router
from .archive import router as archive_router
from .lidar import router as lidar_router

# 聚合所有子模块路由，保持向主入口 main.py 的完美兼容性
router = APIRouter()

router.include_router(crawler_router)
router.include_router(image_router)
router.include_router(video_router)
router.include_router(finetune_router)
router.include_router(config_router)
router.include_router(archive_router)
router.include_router(lidar_router)

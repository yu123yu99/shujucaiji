from fastapi import APIRouter, Depends
from .crawler import router as crawler_router
from .image import router as image_router
from .video import router as video_router
from .inference import router as inference_router
from .config import router as config_router
from .archive import router as archive_router
from .lidar import router as lidar_router
from .upload import router as upload_router
from .dataset import router as dataset_router
from .annotation import router as annotation_router
from .assets import router as assets_router
from .crawler_sessions import router as crawler_sessions_router
from .crawler_site_profiles import router as crawler_site_profiles_router
from .integration import router as integration_router
from .recovery import router as recovery_router
from src.security.auth import require_api_access

# 在聚合路由边界统一认证，避免后续新增接口漏加安全依赖。
router = APIRouter(dependencies=[Depends(require_api_access)])

router.include_router(crawler_router)
router.include_router(image_router)
router.include_router(video_router)
router.include_router(inference_router)
router.include_router(config_router)
router.include_router(archive_router)
router.include_router(lidar_router)
router.include_router(upload_router)
router.include_router(dataset_router)
router.include_router(annotation_router)
router.include_router(assets_router)
router.include_router(crawler_sessions_router)
router.include_router(crawler_site_profiles_router)
router.include_router(integration_router)
router.include_router(recovery_router)


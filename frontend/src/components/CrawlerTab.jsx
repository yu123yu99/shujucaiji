import { useState, useEffect, useRef, useCallback } from 'react';
import { gsap } from 'gsap';
import { useGSAP } from '@gsap/react';
import { apiService } from '../services/api';
import CrawlerForm from './CrawlerForm';
import CrawlerDiagnosticsPanel from './CrawlerDiagnosticsPanel';
import AssetGallery from './AssetGallery';
import { queryAnimationTargets } from '../utils/animationTargets';
import './CrawlerTab.css';

function buildCrawlDiagnostics(response) {
  if (!response?.diagnostics) return null;
  return {
    ...response.diagnostics,
    assets: response?.assets || [],
    manifest_path: response?.manifest_path
  };
}

/**
 * 即时数据爬取与离线批量自动标注 Container 主组件
 * 遵循 SOLID 规范之单一职责原则，将原本大文件拆解，专注于轮询状态更新、数据通信和视图拼装
 */
export default function CrawlerTab({
  images = [],
  onImagesLoaded,
  onImageSelected,
  refreshImagesTrigger,
  onVideoSelected,
  showToast,
  showAlert,
  showConfirm
}) {
  const containerRef = useRef(null);
  const [url, setUrl] = useState('');
  const [loading, setLoading] = useState(false);
  const [crawlDiagnostics, setCrawlDiagnostics] = useState(null);
  const [crawlBrowserFallbackEnabled, setCrawlBrowserFallbackEnabled] = useState(false);
  const [crawlBrowserScrollSteps, setCrawlBrowserScrollSteps] = useState(3);
  const [crawlMode, setCrawlMode] = useState('image'); // image, video
  const [videos, setVideos] = useState([]);
  const [uploadLoading, setUploadLoading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(null);

  const [imgSubTab, setImgSubTab] = useState('library'); // library, trash
  const [actionLoading, setActionLoading] = useState(false);

  // 伪标签自动标注状态
  const [prelabelTaskType, setPrelabelTaskType] = useState('detection'); // detection, classification
  const [prelabelModelSource, setPrelabelModelSource] = useState('onnx'); // onnx, pytorch, api
  const [prelabelModelPath, setPrelabelModelPath] = useState('');
  const [prelabelBackbone, setPrelabelBackbone] = useState('resnet50');
  const [prelabelApiProvider, setPrelabelApiProvider] = useState('openai');
  const [prelabelConfidence, setPrelabelConfidence] = useState(0.25);
  const [models, setModels] = useState([]);
  const [prelabelStatus, setPrelabelStatus] = useState(null);
  const [prelabelLoading, setPrelabelLoading] = useState(false);
  const [apiProvidersConfig, setApiProvidersConfig] = useState({
    openai: true,
    claude: true,
    domestic: true
  });

  // 1. 卡片列表刷新、Tab切换时的交错 stagger 入场动画 (引入更高端的回弹机械感)
  useGSAP(() => {
    const targets = queryAnimationTargets(containerRef, ".image-card, .video-card");
    if (targets.length === 0) return;

    gsap.fromTo(targets,
      { opacity: 0, y: 22, scale: 0.92 },
      { opacity: 1, y: 0, scale: 1, stagger: 0.025, duration: 0.45, ease: "back.out(1.5)" }
    );
  }, { dependencies: [images, videos, imgSubTab, crawlMode], scope: containerRef });

  // 2. 批量标注启动后的动效
  useGSAP(() => {
    if (prelabelStatus && prelabelStatus.status === 'processing') {
      const targets = queryAnimationTargets(containerRef, ".tech-progress-bar, .crawler-progress-desc");
      if (targets.length === 0) return;

      gsap.from(targets, {
        opacity: 0,
        y: 5,
        stagger: 0.05,
        duration: 0.3
      });
    }
  }, { dependencies: [prelabelStatus?.status === 'processing'], scope: containerRef });

  const loadImages = useCallback(async () => {
    try {
      const data = await apiService.getImages();
      if (onImagesLoaded) {
        onImagesLoaded(data);
      }
    } catch (err) {
      console.error(err);
    }
  }, [onImagesLoaded]);

  const loadVideos = useCallback(async () => {
    try {
      const data = await apiService.getVideos();
      setVideos(data);
    } catch (err) {
      console.error(err);
    }
  }, []);

  const loadModels = useCallback(async () => {
    try {
      const data = await apiService.getModels();
      setModels(data);
      if (data.length > 0) {
        setPrelabelModelPath(data[0].local_path);
      }
    } catch (err) {
      console.error("加载模型列表失败:", err);
      showToast("加载预训练模型权重失败", "error");
    }
  }, [showToast]);

  const pollPrelabelStatus = useCallback(() => {
    const interval = setInterval(async () => {
      try {
        const status = await apiService.getAutoPrelabelStatus();
        setPrelabelStatus(status);
        if (status.status === 'completed' || status.status === 'failed') {
          clearInterval(interval);
          setPrelabelLoading(false);
          loadImages();
          if (status.status === 'completed') {
            showToast("批量离线预标注任务已全部完成！", "success");
          } else {
            showToast("批量离线预标注执行失败", "error");
          }
        }
      } catch (err) {
        console.error("轮询自动标注状态失败:", err);
        clearInterval(interval);
        setPrelabelLoading(false);
      }
    }, 1500);
    return interval;
  }, [loadImages, showToast]);

  const loadApiConfig = useCallback(async () => {
    try {
      const settings = await apiService.getApiSettings();
      setApiProvidersConfig({
        openai: !!settings?.openai?.api_key,
        claude: !!settings?.claude?.api_key,
        domestic: !!settings?.domestic?.api_key
      });
    } catch (err) {
      console.error("加载 API 配置失败:", err);
    }
  }, []);

  useEffect(() => {
    loadModels();
    loadApiConfig();
  }, [loadModels, loadApiConfig]);

  useEffect(() => {
    let interval = null;
    const checkInitialStatus = async () => {
      try {
        const status = await apiService.getAutoPrelabelStatus();
        setPrelabelStatus(status);
        if (status.status === 'processing') {
          setPrelabelLoading(true);
          interval = pollPrelabelStatus();
        }
      } catch (err) {
        console.error(err);
      }
    };
    checkInitialStatus();
    return () => {
      if (interval) clearInterval(interval);
    };
  }, [pollPrelabelStatus]);

  const handleStartPrelabel = async () => {
    setPrelabelLoading(true);
    setPrelabelStatus({ status: 'processing', processed_images: 0, total_images: 0, message: '正在启动任务...' });
    try {
      const extraParams = {
        confidence_threshold: parseFloat(prelabelConfidence)
      };
      if (prelabelModelSource === 'onnx' || prelabelModelSource === 'pytorch') {
        extraParams.model_path = prelabelModelPath;
      }
      if (prelabelModelSource === 'pytorch') {
        extraParams.backbone = prelabelBackbone;
      }
      if (prelabelModelSource === 'api') {
        extraParams.api_provider = prelabelApiProvider;
      }

      await apiService.startAutoPrelabel(prelabelModelSource, prelabelTaskType, extraParams);
      showToast("批量预标注任务已在后台成功排期启动", "info");
      pollPrelabelStatus();
    } catch (err) {
      showToast(`启动自动标注任务失败: ${err.message}`, "error");
      setPrelabelLoading(false);
      setPrelabelStatus(null);
    }
  };

  const handleRestoreImage = async (e, id) => {
    e.stopPropagation();
    setActionLoading(true);
    try {
      await apiService.restoreImage(id);
      showToast("图片已从回收站还原并归档图库", "success");
      await loadImages();
    } catch (err) {
      showToast(`还原失败: ${err.message}`, "error");
    } finally {
      setActionLoading(false);
    }
  };

  const handleDeleteImage = async (e, id) => {
    e.stopPropagation();
    showConfirm("永久物理删除", "确定要永久物理删除这张图片及其磁盘文件吗？此操作不可逆，将直接销毁所有标注数据！", async () => {
      setActionLoading(true);
      try {
        await apiService.deleteImage(id);
        showToast("已物理清除磁盘图片及标注关联", "success");
        await loadImages();
      } catch (err) {
        showToast(`删除失败: ${err.message}`, "error");
      } finally {
        setActionLoading(false);
      }
    });
  };

  useEffect(() => {
    if (crawlMode === 'image') {
      loadImages();
    } else {
      loadVideos();
    }
  }, [refreshImagesTrigger, crawlMode, loadImages, loadVideos]);

  const handleCrawl = async (e) => {
    e.preventDefault();
    if (!url) return;
    setLoading(true);
    setCrawlDiagnostics(null);
    const crawlOptions = {
      browser_fallback: {
        enabled: crawlBrowserFallbackEnabled,
        scroll_steps: crawlBrowserScrollSteps
      }
    };
    showToast(crawlMode === 'image' ? '正在采集网页图片资源，请稍候...' : '正在下载归档视频文件，请稍候...', 'info');

    try {
      if (crawlMode === 'image') {
        const res = await apiService.crawlImages(url, crawlOptions);
        setCrawlDiagnostics(buildCrawlDiagnostics(res));
        showAlert(
          "采集任务完成",
          `爬取成功！共找到并下载了 ${res.crawled_count} 张图片，其中导入数据库 ${res.imported_count} 张。`
        );
        loadImages();
      } else {
        const res = await apiService.crawlVideos(url, crawlOptions);
        setCrawlDiagnostics(buildCrawlDiagnostics(res));
        showAlert(
          "采集任务完成",
          `爬取成功！已自动嗅探、下载并保存了 ${res.crawled_count} 个高质量视频文件。`
        );
        loadVideos();
      }
      setUrl('');
    } catch (err) {
      const diagnostics = err.diagnostics || err.detail?.diagnostics || null;
      setCrawlDiagnostics(diagnostics);
      showToast(`采集失败: ${err.message}`, "error");
    } finally {
      setLoading(false);
    }
  };

  const handleImageUpload = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;

    setUploadLoading(true);
    setUploadProgress(0);
    showToast("正在导入本地图像样本...", "info");

    try {
      const result = await apiService.uploadImage(file, setUploadProgress);
      showToast(`图像已导入图库：${result.filename}`, "success");
      await loadImages();
    } catch (err) {
      showToast(`图像导入失败: ${err.message}`, "error");
    } finally {
      setUploadLoading(false);
      setUploadProgress(null);
      event.target.value = "";
    }
  };

  const activeImages = images.filter(img => img.status !== 'discarded');
  const discardedImages = images.filter(img => img.status === 'discarded');

  return (
    <div ref={containerRef} className="crawler-container">
      {/* 左侧爬虫输入面板 (已抽取为高内聚子组件) */}
      <div className="crawler-left-column">
      <CrawlerForm
        crawlMode={crawlMode}
        setCrawlMode={setCrawlMode}
        url={url}
        setUrl={setUrl}
        loading={loading}
        handleCrawl={handleCrawl}
        prelabelTaskType={prelabelTaskType}
        setPrelabelTaskType={setPrelabelTaskType}
        prelabelModelSource={prelabelModelSource}
        setPrelabelModelSource={setPrelabelModelSource}
        prelabelModelPath={prelabelModelPath}
        setPrelabelModelPath={setPrelabelModelPath}
        models={models}
        prelabelBackbone={prelabelBackbone}
        setPrelabelBackbone={setPrelabelBackbone}
        prelabelApiProvider={prelabelApiProvider}
        setPrelabelApiProvider={setPrelabelApiProvider}
        prelabelConfidence={prelabelConfidence}
        setPrelabelConfidence={setPrelabelConfidence}
        prelabelLoading={prelabelLoading}
        handleStartPrelabel={handleStartPrelabel}
        prelabelStatus={prelabelStatus}
        setPrelabelStatus={setPrelabelStatus}
        apiProvidersConfig={apiProvidersConfig}
        uploadLoading={uploadLoading}
        uploadProgress={uploadProgress}
        handleImageUpload={handleImageUpload}
        crawlBrowserFallbackEnabled={crawlBrowserFallbackEnabled}
        setCrawlBrowserFallbackEnabled={setCrawlBrowserFallbackEnabled}
        crawlBrowserScrollSteps={crawlBrowserScrollSteps}
        setCrawlBrowserScrollSteps={setCrawlBrowserScrollSteps}
      />

      <CrawlerDiagnosticsPanel diagnostics={crawlDiagnostics} />
      </div>

      {/* 右侧采集资源显示网格 (已抽取为高内聚子组件) */}
      <AssetGallery
        crawlMode={crawlMode}
        imgSubTab={imgSubTab}
        setImgSubTab={setImgSubTab}
        activeImages={activeImages}
        discardedImages={discardedImages}
        videos={videos}
        loadImages={loadImages}
        loadVideos={loadVideos}
        onImageSelected={onImageSelected}
        onVideoSelected={onVideoSelected}
        handleRestoreImage={handleRestoreImage}
        handleDeleteImage={handleDeleteImage}
        actionLoading={actionLoading}
      />
    </div>
  );
}

import { runtimeConfig } from '../config/runtime';

const BASE_URL = runtimeConfig.apiBaseUrl;

function buildRequestHeaders(options = {}) {
  const headers = new Headers(options.headers || {});
  if (runtimeConfig.apiKey && !headers.has('Authorization') && !headers.has('X-API-Key')) {
    headers.set('Authorization', `Bearer ${runtimeConfig.apiKey}`);
  }
  return headers;
}

async function fetchWithTimeout(url, options = {}) {
  const {
    timeoutMs = runtimeConfig.apiRequestTimeoutMs,
    timeoutMessage = '请求超时，请稍后重试',
    signal: externalSignal,
    ...requestOptions
  } = options;
  const controller = new AbortController();
  let timedOut = false;
  const timeoutId = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  try {
    return await globalThis.fetch(url, {
      ...requestOptions,
      headers: buildRequestHeaders(requestOptions),
      signal: externalSignal || controller.signal
    });
  } catch (error) {
    if (timedOut && !externalSignal) {
      const timeoutError = new Error(timeoutMessage);
      timeoutError.name = 'TimeoutError';
      timeoutError.code = 'REQUEST_TIMEOUT';
      timeoutError.cause = error;
      throw timeoutError;
    }
    throw error;
  } finally {
    window.clearTimeout(timeoutId);
  }
}

export const apiFetch = fetchWithTimeout;
const fetch = apiFetch;

async function createApiError(response, fallbackMessage) {
  let detail = fallbackMessage;
  let payload = null;

  try {
    payload = await response.json();
    detail = payload.detail || payload.message || detail;
  } catch {
    // Keep the fallback message when the server returns non-JSON error bodies.
  }

  const message = detail && typeof detail === 'object'
    ? detail.message || fallbackMessage
    : detail;
  const error = new Error(message);
  error.status = response.status;
  error.detail = detail;
  error.payload = payload;

  if (detail && typeof detail === 'object' && detail.diagnostics) {
    error.diagnostics = detail.diagnostics;
  }

  return error;
}

async function readJsonResponse(response, fallbackMessage) {
  if (!response.ok) {
    throw await createApiError(response, fallbackMessage);
  }
  return response.json();
}

function buildQueryString(params = {}) {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') {
      query.set(key, String(value));
    }
  });
  const serialized = query.toString();
  return serialized ? `?${serialized}` : '';
}

export const apiService = {
  // 快速计算浏览器上传指纹（前 10MB SHA-256 + 文件大小）
  async _calculateFileHash(file) {
    try {
      const slice = file.slice(0, 10 * 1024 * 1024);
      const buffer = await slice.arrayBuffer();
      const hashBuffer = await crypto.subtle.digest('SHA-256', buffer);
      const hashArray = Array.from(new Uint8Array(hashBuffer));
      const hashHex = hashArray.map(b => b.toString(16).padStart(2, '0')).join('');
      return `${hashHex}_${file.size}`;
    } catch (e) {
      return `${file.name}_${file.size}_${file.lastModified}`;
    }
  },

  // 核心分片上传与秒传调度控制机
  async _uploadFileChunks(file, fileType, onProgress = () => {}, options = {}) {
    const fileHash = await this._calculateFileHash(file);

    // 1. 初始化上传会话与秒传碰撞
    const initRes = await fetch(`${BASE_URL}/upload/init`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        filename: file.name,
        total_size: file.size,
        file_md5: fileHash,
        file_type: fileType,
        workspace_id: options.workspaceId || undefined
      })
    });
    if (!initRes.ok) throw new Error('初始化上传会话失败');
    const initData = await initRes.json();

    // 命中秒传直接返回完成
    if (initData.status === 'completed') {
      onProgress(100);
      return initData;
    }

    const { upload_id, chunk_size, uploaded_chunks = [] } = initData;
    const totalChunks = Math.ceil(file.size / chunk_size);
    const uploadedSet = new Set(uploaded_chunks);

    // 2. 依次传输各个分片并回显百分比进度
    for (let idx = 0; idx < totalChunks; idx++) {
      // 命中已有分片，直接跳过并更新进度
      if (uploadedSet.has(idx)) {
        onProgress(Math.round(((idx + 1) / totalChunks) * 100));
        continue;
      }

      const start = idx * chunk_size;
      const end = Math.min(start + chunk_size, file.size);
      const chunkBlob = file.slice(start, end);

      const formData = new FormData();
      formData.append('file', chunkBlob);

      const chunkRes = await fetch(`${BASE_URL}/upload/chunk?upload_id=${upload_id}&chunk_index=${idx}`, {
        method: 'POST',
        body: formData
      });

      if (!chunkRes.ok) {
        throw new Error(`分片 [${idx + 1}/${totalChunks}] 上传失败`);
      }

      onProgress(Math.round(((idx + 1) / totalChunks) * 100));
    }

    // 3. 全部分片上传完成后，通知服务端拼接合并
    const completeRes = await fetch(`${BASE_URL}/upload/complete`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        upload_id,
        filename: file.name,
        file_type: fileType,
        workspace_id: options.workspaceId || undefined
      })
    });
    if (!completeRes.ok) throw new Error('合并文件分片失败');
    return completeRes.json();
  },

  /**
   * 即时爬取图片
   */
  async crawlImages(url, crawlOptions = {}) {
    const response = await fetch(`${BASE_URL}/crawl`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, ...crawlOptions }),
      timeoutMs: runtimeConfig.crawlRequestTimeoutMs,
      timeoutMessage: '采集请求超时，请减少分页或资源数量后重试'
    });
    if (!response.ok) throw await createApiError(response, 'Crawl failed');
    return response.json();
  },

  async getCrawlerProfiles() {
    const response = await fetch(`${BASE_URL}/config/crawler-profiles`);
    return readJsonResponse(response, 'Failed to load crawler profiles');
  },

  async getCrawlerCredentialProfiles() {
    const response = await fetch(`${BASE_URL}/config/crawler-credential-profiles`);
    return readJsonResponse(response, 'Failed to load crawler credential profiles');
  },

  async getCrawlerSessions() {
    const response = await fetch(`${BASE_URL}/crawler-sessions`);
    return readJsonResponse(response, 'Failed to load crawler sessions');
  },

  async importCrawlerSession(payload) {
    const response = await fetch(`${BASE_URL}/crawler-sessions/import`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to import crawler session');
  },

  async startInteractiveCrawlerSession(payload) {
    const response = await fetch(`${BASE_URL}/crawler-sessions/interactive/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to start interactive crawler session');
  },

  async getInteractiveCrawlerSession(operationId) {
    const response = await fetch(`${BASE_URL}/crawler-sessions/interactive/${encodeURIComponent(operationId)}`);
    return readJsonResponse(response, 'Failed to load interactive crawler session');
  },

  async captureInteractiveCrawlerSession(operationId, payload = {}) {
    const response = await fetch(`${BASE_URL}/crawler-sessions/interactive/${encodeURIComponent(operationId)}/capture`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to capture interactive crawler session');
  },

  async cancelInteractiveCrawlerSession(operationId) {
    const response = await fetch(`${BASE_URL}/crawler-sessions/interactive/${encodeURIComponent(operationId)}/cancel`, {
      method: 'POST'
    });
    return readJsonResponse(response, 'Failed to cancel interactive crawler session');
  },

  async verifyCrawlerSession(profileId, targetUrl = null) {
    const response = await fetch(`${BASE_URL}/crawler-sessions/${encodeURIComponent(profileId)}/verify`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target_url: targetUrl || undefined })
    });
    return readJsonResponse(response, 'Failed to verify crawler session');
  },

  async updateCrawlerSession(profileId, enabled) {
    const response = await fetch(`${BASE_URL}/crawler-sessions/${encodeURIComponent(profileId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled })
    });
    return readJsonResponse(response, 'Failed to update crawler session');
  },

  async deleteCrawlerSession(profileId) {
    const response = await fetch(`${BASE_URL}/crawler-sessions/${encodeURIComponent(profileId)}`, {
      method: 'DELETE'
    });
    return readJsonResponse(response, 'Failed to delete crawler session');
  },

  async preflightCrawl(url, crawlOptions = {}) {
    const response = await fetch(`${BASE_URL}/crawl-preflight`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, ...crawlOptions })
    });
    return readJsonResponse(response, 'Failed to run crawl preflight');
  },

  async saveCrawlerSiteProfile(payload) {
    const response = await fetch(`${BASE_URL}/crawler-site-profiles`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to save crawler site profile');
  },

  async getCrawlerSiteProfiles(options = {}) {
    const response = await fetch(`${BASE_URL}/crawler-site-profiles${buildQueryString(options)}`);
    return readJsonResponse(response, 'Failed to load crawler site profiles');
  },

  async updateCrawlerSiteProfile(profileId, payload) {
    const response = await fetch(`${BASE_URL}/crawler-site-profiles/${encodeURIComponent(profileId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to update crawler site profile');
  },

  async deleteCrawlerSiteProfile(profileId) {
    const response = await fetch(`${BASE_URL}/crawler-site-profiles/${encodeURIComponent(profileId)}`, {
      method: 'DELETE'
    });
    return readJsonResponse(response, 'Failed to delete crawler site profile');
  },

  async getCrawlJobs(options = {}) {
    const response = await fetch(`${BASE_URL}/crawl-jobs${buildQueryString(options)}`);
    return readJsonResponse(response, 'Failed to load crawl jobs');
  },

  async getCrawlJob(jobId, options = {}) {
    const response = await fetch(`${BASE_URL}/crawl-jobs/${encodeURIComponent(jobId)}${buildQueryString(options)}`);
    return readJsonResponse(response, 'Failed to load crawl job');
  },

  async getCrawlJobRetryRequest(jobId) {
    const response = await fetch(`${BASE_URL}/crawl-jobs/${encodeURIComponent(jobId)}/retry-request`);
    return readJsonResponse(response, 'Failed to load crawl job retry request');
  },

  async retryCrawlJob(jobId) {
    const response = await fetch(`${BASE_URL}/crawl-jobs/${encodeURIComponent(jobId)}/retry`, {
      method: 'POST'
    });
    return readJsonResponse(response, 'Failed to requeue crawl job');
  },

  async retryCrawlJobs(jobIds) {
    const response = await fetch(`${BASE_URL}/crawl-jobs/retry-batch`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ job_ids: jobIds })
    });
    return readJsonResponse(response, 'Failed to requeue crawl jobs');
  },

  async createCrawlBatch(payload) {
    const response = await fetch(`${BASE_URL}/crawl-batch`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to create crawl batch');
  },

  async discoverCrawlLinks(payload) {
    const response = await fetch(`${BASE_URL}/crawl-discover`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to discover crawl links');
  },

  async executeCrawlJob(jobId) {
    const response = await fetch(`${BASE_URL}/crawl-jobs/${encodeURIComponent(jobId)}/execute`, {
      method: 'POST'
    });
    return readJsonResponse(response, 'Failed to execute crawl job');
  },

  async cancelCrawlJob(jobId) {
    const response = await fetch(`${BASE_URL}/crawl-jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: 'POST'
    });
    return readJsonResponse(response, 'Failed to cancel crawl job');
  },

  async executeNextCrawlJob(options = {}) {
    const response = await fetch(`${BASE_URL}/crawl-jobs/execute-next`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(options)
    });
    return readJsonResponse(response, 'Failed to execute next crawl job');
  },

  async executeQueuedCrawlJobs(options = {}) {
    const response = await fetch(`${BASE_URL}/crawl-jobs/execute-queued`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(options)
    });
    return readJsonResponse(response, 'Failed to execute queued crawl jobs');
  },

  async startCrawlerQueueWorker(options = {}) {
    const response = await fetch(`${BASE_URL}/crawl-jobs/queue-worker/start`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(options)
    });
    return readJsonResponse(response, 'Failed to start crawler queue worker');
  },

  async getCrawlerQueueWorkerStatus() {
    const response = await fetch(`${BASE_URL}/crawl-jobs/queue-worker/status`);
    return readJsonResponse(response, 'Failed to load crawler queue worker status');
  },

  async stopCrawlerQueueWorker() {
    const response = await fetch(`${BASE_URL}/crawl-jobs/queue-worker/stop`, {
      method: 'POST'
    });
    return readJsonResponse(response, 'Failed to stop crawler queue worker');
  },

  /**
   * 获取所有图片
   */
  async getImages() {
    const response = await fetchWithTimeout(`${BASE_URL}/images`);
    return readJsonResponse(response, 'Failed to load images');
  },

  /**
   * 获取图片详细信息及标注
   */
  async getImageDetails(id) {
    const response = await fetch(`${BASE_URL}/images/${id}`);
    if (!response.ok) throw new Error('Failed to load image details');
    return response.json();
  },

  /**
   * 获取多版本标注共识比对报告
   */
  async getImageConsensus(id, v1 = null, v2 = null) {
    let url = `${BASE_URL}/images/${id}/consensus`;
    const params = [];
    if (v1 !== null) params.push(`v1=${v1}`);
    if (v2 !== null) params.push(`v2=${v2}`);
    if (params.length > 0) {
      url += `?${params.join('&')}`;
    }
    const response = await fetch(url);
    if (!response.ok) throw new Error('Failed to compute annotation consensus');
    return response.json();
  },

  /**
   * 提交标注共识仲裁裁决
   */
  async resolveImageConsensus(id, annotationType, v1, v2, strategy, username = null) {
    const response = await fetch(`${BASE_URL}/images/${id}/consensus/resolve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        annotation_type: annotationType,
        v1_version: v1,
        v2_version: v2,
        strategy,
        username
      })
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Failed to resolve annotation consensus');
    }
    return response.json();
  },

  /**
   * 获取视频抽帧导入的实时进度与状态
   */
  async getVideoImportStatus(taskId) {
    const response = await fetch(`${BASE_URL}/import-frames/status?task_id=${taskId}`);
    if (!response.ok) throw new Error('Failed to load video import status');
    return response.json();
  },


  /**
   * 图像预处理
   */
  async processImage(imageId, pipelineConfigs) {
    const response = await fetch(`${BASE_URL}/process`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ image_id: imageId, pipeline_configs: pipelineConfigs })
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Image processing failed');
    }
    return response.json();
  },

  /**
   * 一键 AI 预标注
   */
  async predictPrelabel(imageId, modelSource, taskType, extraParams = {}) {
    const payload = {
      image_id: imageId,
      model_source: modelSource,
      task_type: taskType,
      ...extraParams
    };
    const response = await fetch(`${BASE_URL}/predict`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Prediction failed');
    }
    return response.json();
  },

  /**
   * 保存标注数据
   */
  async saveAnnotations(imageId, annotationType, annotations, username = null) {
    const response = await fetch(`${BASE_URL}/annotate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        image_id: imageId,
        annotation_type: annotationType,
        annotations,
        username
      })
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Failed to save annotations');
    }
    return response.json();
  },

  /**
   * 锁定单张图片以防多人标注冲突（自适应支持细粒度或整图锁）
   */
  async lockImage(imageId, username, annotationType = null) {
    const payload = { username };
    if (annotationType) payload.annotation_type = annotationType;

    const response = await fetch(`${BASE_URL}/images/${imageId}/lock`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Failed to lock image');
    }
    return response.json();
  },

  /**
   * 解锁单张图片（自适应支持细粒度或整图锁）
   */
  async unlockImage(imageId, username, annotationType = null) {
    const payload = { username };
    if (annotationType) payload.annotation_type = annotationType;

    const response = await fetch(`${BASE_URL}/images/${imageId}/unlock`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Failed to unlock image');
    }
    return response.json();
  },

  /**
   * 查询单张图片的占用锁定状态（支持可选细粒度类型查询）
   */
  async getImageLockStatus(imageId, annotationType = null) {
    let url = `${BASE_URL}/images/${imageId}/lock-status`;
    if (annotationType) {
      url += `?annotation_type=${encodeURIComponent(annotationType)}`;
    }
    const response = await fetch(url);
    if (!response.ok) throw new Error('Failed to check image lock status');
    return response.json();
  },

  /**
   * 检查当前标注数据与数据集版本是否满足训练准备交付条件
   */
  async getTrainingDataReadiness(taskType, labelMap, datasetVersionId = '', workspaceId = '') {
    const response = await fetch(`${BASE_URL}/integration/training-preparation/readiness`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        task_type: taskType,
        label_map: labelMap,
        dataset_version_id: datasetVersionId || null,
        workspace_id: workspaceId || null
      })
    });
    return readJsonResponse(response, 'Failed to check training data readiness');
  },

  async getDatasetVersions(options = {}) {
    const response = await fetch(
      `${BASE_URL}/integration/dataset-versions${buildQueryString(options)}`
    );
    return readJsonResponse(response, 'Failed to load dataset versions');
  },

  async getDatasetVersionTrainingSummary(versionId) {
    const response = await fetch(
      `${BASE_URL}/integration/dataset-versions/${encodeURIComponent(versionId)}/training-summary`
    );
    return readJsonResponse(response, 'Failed to load dataset version training summary');
  },

  async getDatasetVersionLineageSummary(versionId) {
    const response = await fetch(
      `${BASE_URL}/integration/dataset-versions/${encodeURIComponent(versionId)}/lineage-summary`
    );
    return readJsonResponse(response, 'Failed to load dataset version lineage summary');
  },

  async createDatasetVersionFromCurrentDataset({
    name,
    description = '',
    exportFormat = 'yolo',
    workspaceId = ''
  }) {
    const response = await fetch(`${BASE_URL}/integration/dataset-versions/from-current-dataset`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name,
        description,
        export_format: exportFormat,
        workspace_id: workspaceId || null
      })
    });
    return readJsonResponse(response, 'Failed to create dataset version from current dataset');
  },

  /**
   * Check whether the current library can be packaged in the requested export format.
   */
  async getExportReadiness(format) {
    const response = await fetch(`${BASE_URL}/export-dataset/readiness?format=${encodeURIComponent(format)}`);
    return readJsonResponse(response, 'Failed to check export dataset readiness');
  },

  /**
   * Start a dataset export task after backend readiness gates pass.
   */
  async startExportDataset(format) {
    const response = await fetch(`${BASE_URL}/export-dataset?format=${encodeURIComponent(format)}`);
    return readJsonResponse(response, 'Failed to start dataset export');
  },

  /**
   * 视频上传接口
   */
  async uploadVideo(file, onProgress = () => {}) {
    return this._uploadFileChunks(file, 'video', onProgress);
  },

  async uploadImage(file, onProgress = () => {}) {
    return this._uploadFileChunks(file, 'image', onProgress);
  },

  async uploadAsset(file, modality, workspaceId = '', onProgress = () => {}) {
    return this._uploadFileChunks(
      file,
      modality,
      onProgress,
      { workspaceId }
    );
  },

  /**
   * 爬取视频接口
   */
  async crawlVideos(url, crawlOptions = {}) {
    const response = await fetch(`${BASE_URL}/crawl-video`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, ...crawlOptions }),
      timeoutMs: runtimeConfig.crawlRequestTimeoutMs,
      timeoutMessage: '采集请求超时，请减少分页或资源数量后重试'
    });
    if (!response.ok) {
      throw await createApiError(response, 'Crawl video failed');
    }
    return response.json();
  },

  /**
   * 获取所有视频列表
   */
  async getVideos() {
    const response = await fetch(`${BASE_URL}/videos`);
    if (!response.ok) throw new Error('Failed to load videos');
    return response.json();
  },

  /**
   * 视频预处理
   */
  async processVideo(videoPath, pipelineConfigs) {
    const response = await fetch(`${BASE_URL}/process-video`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ video_path: videoPath, pipeline_configs: pipelineConfigs })
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Video processing failed');
    }
    return response.json();
  },

  /**
   * 获取所有本地模型
   */
  async getModels() {
    const response = await fetchWithTimeout(`${BASE_URL}/models`);
    return readJsonResponse(response, 'Failed to load models');
  },

  /**
   * 上传本地模型权重
   */
  async uploadModel(file, onProgress = () => {}) {
    return this._uploadFileChunks(file, 'model', onProgress);
  },

  /**
   * 从废弃回收站找回/还原图片
   */
  async restoreImage(imageId) {
    const response = await fetch(`${BASE_URL}/images/${imageId}/restore`, {
      method: 'POST'
    });
    if (!response.ok) throw new Error('Failed to restore image');
    return response.json();
  },

  /**
   * 彻底物理删除图片
   */
  async deleteImage(imageId) {
    const response = await fetch(`${BASE_URL}/images/${imageId}`, {
      method: 'DELETE'
    });
    if (!response.ok) throw new Error('Failed to delete image');
    return response.json();
  },

  /**
   * 一键启动海量未标注图库伪标签自动离线标注任务
   */
  async startAutoPrelabel(modelSource, taskType, extraParams = {}) {
    const payload = {
      model_source: modelSource,
      task_type: taskType,
      ...extraParams
    };
    const response = await fetch(`${BASE_URL}/auto-prelabel`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Pseudo-labeling scheduling failed');
    }
    return response.json();
  },

  /**
   * 获取离线批量自动标注任务的实时进度与状态
   */
  async getAutoPrelabelStatus() {
    const response = await fetch(`${BASE_URL}/auto-prelabel/status`);
    if (!response.ok) throw new Error('Failed to load pseudo-label status');
    return response.json();
  },

  /**
   * 获取全局大模型 API 连接设置（Key已打掩码）
   */
  async getApiSettings() {
    const response = await fetch(`${BASE_URL}/config/api-settings`);
    if (!response.ok) throw new Error('Failed to load API settings');
    return response.json();
  },

  /**
   * 提交保存新修改的大模型 API 设置
   */
  async saveApiSettings(settings) {
    const response = await fetch(`${BASE_URL}/config/api-settings`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settings)
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Failed to save API settings');
    }
    return response.json();
  },

  /**
   * 获取某任务类型下所有的已标定类别列表
   */
  async getDatasetClasses(taskType) {
    const response = await fetch(`${BASE_URL}/dataset/classes?task_type=${encodeURIComponent(taskType)}`);
    if (!response.ok) throw new Error('Failed to load dataset classes');
    return response.json();
  },

  async getDatasetClassDistribution(taskType) {
    const response = await fetchWithTimeout(`${BASE_URL}/dataset/class-distribution?task_type=${encodeURIComponent(taskType)}`);
    return readJsonResponse(response, 'Failed to load dataset class distribution');
  },

  /**
   * 获取所有视频任务历史及实时状态列表
   */
  async getVideoTasks() {
    const response = await fetchWithTimeout(`${BASE_URL}/video-tasks`);
    return readJsonResponse(response, 'Failed to load video tasks');
  },

  /**
   * 物理删除视频处理任务记录及对应 MP4 物理导出文件
   */
  async deleteVideoTask(taskId) {
    const response = await fetch(`${BASE_URL}/video-tasks/${taskId}`, {
      method: 'DELETE'
    });
    if (!response.ok) throw new Error('Failed to delete video task');
    return response.json();
  },

  /**
   * 获取异步视频处理的状态
   */
  async getVideoStatus(taskId) {
    const response = await fetch(`${BASE_URL}/process-video/status?task_id=${taskId}`);
    if (!response.ok) throw new Error('Failed to load video process status');
    return response.json();
  },

  /**
   * 智能主动学习（Active Learning）推荐未标注图像
   */
  async getActiveLearningRecommendations() {
    const response = await fetch(`${BASE_URL}/images/active-learning-recommend`, {
      method: 'POST'
    });
    if (!response.ok) throw new Error('Failed to fetch active learning recommendations');
    return response.json();
  },

  /**
   * 一键清除衍生算子预览缓存
   */
  async cleanupPreviewCache() {
    const response = await fetch(`${BASE_URL}/config/cleanup-preview`, {
      method: 'POST'
    });
    if (!response.ok) throw new Error('Failed to clean preview cache');
    return response.json();
  },

  /**
   * 交互式 GrabCut 分割，提取多边形顶点
   */
  async scanMissingImageRecords() {
    const response = await fetch(`${BASE_URL}/storage/integrity/missing-images`);
    if (!response.ok) throw new Error('Failed to scan missing image records');
    return response.json();
  },

  async cleanupMissingImageRecords(confirm = false) {
    const response = await fetch(`${BASE_URL}/storage/integrity/cleanup-missing-images`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ confirm })
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Failed to cleanup missing image records');
    }
    return response.json();
  },

  async getMissingVideoRecords() {
    const response = await fetch(`${BASE_URL}/storage/integrity/missing-videos`);
    if (!response.ok) throw new Error('Failed to scan missing video records');
    return response.json();
  },

  async cleanupMissingVideoRecords(confirm = false) {
    const response = await fetch(`${BASE_URL}/storage/integrity/cleanup-missing-videos`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ confirm })
    });
    if (!response.ok) throw new Error('Failed to clean missing video records');
    return response.json();
  },

  async grabcutInteract(imageId, bbox = null, clicks = null) {
    const response = await fetch(`${BASE_URL}/images/${imageId}/grabcut`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ bbox, clicks })
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'GrabCut interaction failed');
    }
    return response.json();
  },

  /**
   * 视频抽帧导入数据大盘
   */
  async importVideoFrames(videoPath, sampleRate = 1.0, method = 'fps', motionThreshold = 5.0) {
    const response = await fetch(`${BASE_URL}/import-frames`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ video_path: videoPath, sample_rate: sampleRate, method, motion_threshold: motionThreshold })
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Failed to import video frames');
    }
    return response.json();
  },

  /**
   * 获取相机标定参数
   */
  async getCalibrationSettings() {
    const response = await fetch(`${BASE_URL}/config/calibration`);
    if (!response.ok) throw new Error('Failed to load calibration settings');
    return response.json();
  },

  /**
   * 保存相机标定参数
   */
  async saveCalibrationSettings(settings) {
    const response = await fetch(`${BASE_URL}/config/calibration`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settings)
    });
    if (!response.ok) throw new Error('Failed to save calibration settings');
    return response.json();
  },

  /**
   * 获取分布式 Celery Worker 计算节点列表
   */
  async getCeleryWorkers() {
    const response = await fetchWithTimeout(`${BASE_URL}/celery/workers`);
    return readJsonResponse(response, 'Failed to fetch Celery workers');
  },

  /**
   * 清除不活跃离线 Worker
   */
  async cleanupOfflineWorkers() {
    const response = await fetch(`${BASE_URL}/celery/workers/cleanup`, {
      method: 'POST'
    });
    if (!response.ok) throw new Error('Failed to cleanup offline workers');
    return response.json();
  },

  /**
   * 一键启动数据归档清洗与健康审计 Pipeline
   */
  async startAuditPipeline(path = "", retentionDays = 30, blurThreshold = null, duplicateThreshold = null) {
    const response = await fetch(`${BASE_URL}/archive/audit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        path,
        retention_days: retentionDays,
        blur_threshold: blurThreshold,
        duplicate_threshold: duplicateThreshold
      })
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Failed to start archive audit pipeline');
    }
    return response.json();
  },

  /**
   * 获取归档审计任务的实时进度与状态
   */
  async getAuditStatus(taskId) {
    const response = await fetch(`${BASE_URL}/archive/audit/status?task_id=${encodeURIComponent(taskId)}`);
    if (!response.ok) throw new Error('Failed to load audit status');
    return response.json();
  },

  /**
   * 获取最近一次成功的归档健康审计可视化数据报表
   */
  async getLatestAuditReport() {
    const response = await fetch(`${BASE_URL}/archive/audit/report`);
    if (!response.ok) throw new Error('Failed to load latest audit report');
    return response.json();
  },

  async getStorageHygienePreview() {
    const response = await fetch(`${BASE_URL}/archive/storage-hygiene/preview`);
    return readJsonResponse(response, 'Failed to load storage hygiene preview');
  },

  /**
   * 激光雷达点云高性能直通滤波与体素下采样处理接口
   */
  async processLidarPoints(points, voxelSize = null, xRange = null, yRange = null, zRange = null) {
    const payload = { points };
    if (voxelSize !== null) payload.voxel_size = parseFloat(voxelSize);
    if (xRange !== null) payload.x_range = xRange;
    if (yRange !== null) payload.y_range = yRange;
    if (zRange !== null) payload.z_range = zRange;

    const response = await fetch(`${BASE_URL}/lidar/process`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Lidar processing failed');
    }
    return response.json();
  },

  /**
   * 保存跨模态 3D 激光雷达立体边界框标注
   */
  async saveLidarAnnotation(imageId, label, boxPos, boxSize, boxYaw, version = 1) {
    const payload = {
      image_id: parseInt(imageId),
      label,
      box_pos: boxPos,
      box_size: boxSize,
      box_yaw: parseFloat(boxYaw),
      version: parseInt(version)
    };
    const response = await fetch(`${BASE_URL}/lidar/annotate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Failed to save 3D annotations');
    }
    return response.json();
  },

  /**
   * 获取指定图片的跨模态 3D 激光雷达标注数据
   */
  async getLidarAnnotations(imageId) {
    const response = await fetch(`${BASE_URL}/lidar/annotations/${imageId}`);
    if (!response.ok) throw new Error('Failed to load 3D annotations');
    return response.json();
  },

  /**
   * 级联八叉树视锥裁剪与流式按需加载切片请求
   */
  async getOctreeSlice(imageId, frustumMin, frustumMax) {
    const response = await fetch(`${BASE_URL}/lidar/octree-slice`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        image_id: parseInt(imageId),
        frustum_min: frustumMin,
        frustum_max: frustumMax
      })
    });
    if (!response.ok) throw new Error('Failed to fetch octree-sliced lidar points');
    return response.json();
  },

  /**
   * 获取全局系统健康底座、限流配额及三方API熔断网关大盘状态
   */
  async getSystemStatus() {
    const response = await fetchWithTimeout(`${BASE_URL}/config/system-status`);
    return readJsonResponse(response, 'Failed to load system health status');
  },

  async getDatabaseBackups() {
    const response = await fetchWithTimeout(`${BASE_URL}/recovery/database/backups`);
    return readJsonResponse(response, 'Failed to load database backups');
  },

  async createDatabaseBackup() {
    const response = await fetchWithTimeout(`${BASE_URL}/recovery/database/backups`, {
      method: 'POST'
    });
    return readJsonResponse(response, 'Failed to create database backup');
  },

  async verifyDatabaseBackup(filename) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/recovery/database/backups/${encodeURIComponent(filename)}/verify`,
      { method: 'POST' }
    );
    return readJsonResponse(response, 'Failed to verify database backup');
  },

  async getDatabaseRestorePreflight(filename) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/recovery/database/backups/${encodeURIComponent(filename)}/restore-preflight`,
      { method: 'POST' }
    );
    return readJsonResponse(response, 'Failed to preflight database restore');
  },

  /**
   * 基于非线性 CTRV 卡尔曼滤波的时序外推
   */
  async extrapolateCtrv(pos, size, yaw, steps, vLong, vLat, yawRate = 0.0, feedbackErrors = [], modelType = 'ctrv', qNoise = null, rNoise = null, aLong = 0.0, aLat = 0.0) {
    const response = await fetch(`${BASE_URL}/lidar/extrapolate-ctrv`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        pos,
        size,
        yaw: parseFloat(yaw),
        steps: parseInt(steps),
        v_long: parseFloat(vLong),
        v_lat: parseFloat(vLat),
        yaw_rate: parseFloat(yawRate),
        feedback_errors: feedbackErrors,
        model_type: modelType,
        q_noise: qNoise !== null ? parseFloat(qNoise) : null,
        r_noise: rNoise !== null ? parseFloat(rNoise) : null,
        a_long: parseFloat(aLong),
        a_lat: parseFloat(aLat)
      })
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'CTRV/CA Extrapolation failed');
    }
    return response.json();
  },

  /**
   * 接收前端用户手动标定修正观测值，执行卡尔曼滤波器双向闭环校准
   */
  async feedbackCalibrate(history, targetT, calibPos) {
    const response = await fetch(`${BASE_URL}/lidar/feedback-calibrate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        history,
        target_t: parseFloat(targetT),
        calib_pos: calibPos
      })
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Feedback calibration failed');
    }
    return response.json();
  },

  /**
   * 共享内存并发诊断大盘
   */
  async getShmDiagnostics() {
    const response = await fetch(`${BASE_URL}/system/shm-diagnostics`);
    if (!response.ok) throw new Error('Failed to load SHM diagnostics');
    return response.json();
  },

  /**
   * 3D Oriented Bounding Box 立体 IoU 计算
   */
  async calculate3DIou(box1, box2) {
    const response = await fetch(`${BASE_URL}/lidar/calculate-3d-iou`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ box1, box2 })
    });
    if (!response.ok) throw new Error('Failed to calculate 3D IoU');
    return response.json();
  },

  /**
   * 下游 PointPillars 模型 ONNX 预测与前向推理对比
   */
  async predictOnnx(imageId, onnxPath = null) {
    const response = await fetch(`${BASE_URL}/lidar/predict-onnx`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        image_id: parseInt(imageId),
        onnx_path: onnxPath
      })
    });
    if (!response.ok) throw new Error('Failed to run downstream ONNX prediction');
    return response.json();
  },

  /**
   * 获取全局图像处理算子配置参数
   */
  async getProcessorSettings() {
    const response = await fetch(`${BASE_URL}/config/processors`);
    if (!response.ok) throw new Error('Failed to load image processor settings');
    return response.json();
  },

  /**
   * 保存全局图像处理算子配置参数
   */
  async saveProcessorSettings(settings) {
    const response = await fetch(`${BASE_URL}/config/processors`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settings)
    });
    if (!response.ok) throw new Error('Failed to save image processor settings');
    return response.json();
  },

  /**
   * 保存主动学习（Active Learning）全局参数
   */
  async saveActiveLearningSettings(settings) {
    const response = await fetch(`${BASE_URL}/config/active-learning`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(settings)
    });
    if (!response.ok) throw new Error('Failed to save active learning settings');
    return response.json();
  },

  /**
   * 获取主动学习聚类及多样性数据大盘
   */
  async getActiveLearningClustering() {
    const response = await fetch(`${BASE_URL}/images/active-learning/clustering`);
    if (!response.ok) throw new Error('Failed to load active learning clustering data');
    return response.json();
  },

  /**
   * 启动一键数据集流水线（采集 -> DAG处理 -> 预标注 -> 导出）
   */
  async runIntegrationPipeline(payload) {
    const response = await fetch(`${BASE_URL}/integration/run-pipeline`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to start integration pipeline');
  },

  /**
   * 获取一键数据集流水线的执行进度与结果
   */
  async getIntegrationPipelineStatus(taskId) {
    const response = await fetch(`${BASE_URL}/integration/run-pipeline/status?task_id=${encodeURIComponent(taskId)}`);
    return readJsonResponse(response, 'Failed to fetch integration pipeline status');
  },

  async getWorkspaceLifecycleSummary() {
    const response = await fetchWithTimeout(`${BASE_URL}/integration/workspace-lifecycle/summary`);
    return readJsonResponse(response, 'Failed to load workspace lifecycle summary');
  },

  async getTrainingPreparationSummary() {
    const response = await fetchWithTimeout(`${BASE_URL}/integration/training-preparation/summary`);
    return readJsonResponse(response, 'Failed to load training preparation summary');
  },

  async refreshTrainingPreparationSummary() {
    const response = await fetchWithTimeout(`${BASE_URL}/integration/training-preparation/summary/refresh`, {
      method: 'POST'
    });
    return readJsonResponse(response, 'Failed to refresh training preparation summary');
  },

  async startStorageIntegrityScan() {
    const response = await fetchWithTimeout(`${BASE_URL}/assets/storage-integrity/scans`, {
      method: 'POST'
    });
    return readJsonResponse(response, 'Failed to start storage integrity scan');
  },

  async getStorageIntegrityStatus() {
    const response = await fetchWithTimeout(`${BASE_URL}/assets/storage-integrity/status`);
    return readJsonResponse(response, 'Failed to load storage integrity status');
  },

  async getAssetCapabilities() {
    const response = await fetchWithTimeout(`${BASE_URL}/assets/capabilities`);
    return readJsonResponse(response, 'Failed to load asset capabilities');
  },

  async getAssetWorkspaces(options = {}) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/workspaces${buildQueryString(options)}`
    );
    return readJsonResponse(response, 'Failed to load asset workspaces');
  },

  async createAssetWorkspace(payload) {
    const response = await fetchWithTimeout(`${BASE_URL}/assets/workspaces`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to create asset workspace');
  },

  async registerAsset(payload) {
    const response = await fetchWithTimeout(`${BASE_URL}/assets`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to register asset');
  },

  async getAssets(options = {}) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets${buildQueryString(options)}`
    );
    return readJsonResponse(response, 'Failed to load assets');
  },

  async getAssetAnnotations(assetId, options = {}) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/${encodeURIComponent(assetId)}/annotations${buildQueryString(options)}`
    );
    return readJsonResponse(response, 'Failed to load asset annotations');
  },

  async getAssetAnnotationQuality(options = {}) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/annotation-quality${buildQueryString(options)}`
    );
    return readJsonResponse(response, 'Failed to load annotation quality');
  },

  async addAssetAnnotation(assetId, payload) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/${encodeURIComponent(assetId)}/annotations`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }
    );
    return readJsonResponse(response, 'Failed to add asset annotation');
  },

  async addAssetAnnotationsBatch(items) {
    const response = await fetchWithTimeout(`${BASE_URL}/assets/annotations/batch`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items })
    });
    return readJsonResponse(response, 'Failed to add asset annotations batch');
  },

  async updateAssetStatus(assetId, status) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/${encodeURIComponent(assetId)}/status`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status })
      }
    );
    return readJsonResponse(response, 'Failed to update asset status');
  },

  async createAssetDerivation(assetId, payload) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/${encodeURIComponent(assetId)}/derivations`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }
    );
    return readJsonResponse(response, 'Failed to register derived asset');
  },

  async getAssetLineage(assetId) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/${encodeURIComponent(assetId)}/lineage`
    );
    return readJsonResponse(response, 'Failed to load asset lineage');
  },

  async createAssetProcessingJob(assetId, payload) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/${encodeURIComponent(assetId)}/processing-jobs`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }
    );
    return readJsonResponse(response, 'Failed to create asset processing job');
  },

  async createAssetProcessingJobsBatch(payload) {
    const response = await fetchWithTimeout(`${BASE_URL}/assets/processing-jobs/batch`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to create asset processing jobs batch');
  },

  async getAssetProcessingJobs(options = {}) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/processing-jobs${buildQueryString(options)}`
    );
    return readJsonResponse(response, 'Failed to load asset processing jobs');
  },

  async getAssetProcessingJobSummary(options = {}) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/processing-jobs/summary${buildQueryString(options)}`
    );
    return readJsonResponse(response, 'Failed to load asset processing job summary');
  },

  async getAssetProcessingJobEvents(jobId, options = {}) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/processing-jobs/${encodeURIComponent(jobId)}/events${buildQueryString(options)}`
    );
    return readJsonResponse(response, 'Failed to load asset processing job events');
  },

  async getProcessingOperators(options = {}) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/processing-operators${buildQueryString(options)}`
    );
    return readJsonResponse(response, 'Failed to load processing operators');
  },

  async getProcessingWorkers(options = {}) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/processing-workers${buildQueryString(options)}`
    );
    return readJsonResponse(response, 'Failed to load processing workers');
  },

  async claimAssetProcessingJob(payload) {
    const response = await fetchWithTimeout(`${BASE_URL}/assets/processing-jobs/claim`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to claim asset processing job');
  },

  async executeNextAssetProcessingJob(payload = {}) {
    const response = await fetchWithTimeout(`${BASE_URL}/assets/processing-jobs/execute-next`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to execute local asset processing job');
  },

  async executeQueuedAssetProcessingJobs(payload = {}) {
    const response = await fetchWithTimeout(`${BASE_URL}/assets/processing-jobs/execute-queued`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to execute queued local asset processing jobs');
  },

  async recoverExpiredAssetProcessingJobs() {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/processing-jobs/recover-expired`,
      { method: 'POST' }
    );
    return readJsonResponse(response, 'Failed to recover expired asset processing jobs');
  },

  async heartbeatAssetProcessingJob(jobId, payload) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/processing-jobs/${encodeURIComponent(jobId)}/heartbeat`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }
    );
    return readJsonResponse(response, 'Failed to renew asset processing lease');
  },

  async completeAssetProcessingJob(jobId, payload) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/processing-jobs/${encodeURIComponent(jobId)}/complete`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }
    );
    return readJsonResponse(response, 'Failed to complete asset processing job');
  },

  async failAssetProcessingJob(jobId, payload) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/processing-jobs/${encodeURIComponent(jobId)}/fail`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }
    );
    return readJsonResponse(response, 'Failed to fail asset processing job');
  },

  async retryAssetProcessingJob(jobId) {
    const response = await fetchWithTimeout(
      `${BASE_URL}/assets/processing-jobs/${encodeURIComponent(jobId)}/retry`,
      { method: 'POST' }
    );
    return readJsonResponse(response, 'Failed to retry asset processing job');
  },

  /**
   * 测试单张图片的 AI 预标注效果（用于 Prompt 调试预览）
   */
  async testPrelabel(payload) {
    const response = await fetch(`${BASE_URL}/integration/test-prelabel`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    });
    return readJsonResponse(response, 'Failed to run prelabel test');
  }
};

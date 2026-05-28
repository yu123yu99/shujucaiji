const BASE_URL = '/api';

export const apiService = {
  /**
   * 即时爬取图片
   */
  async crawlImages(url) {
    const response = await fetch(`${BASE_URL}/crawl`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url })
    });
    if (!response.ok) throw new Error('Crawl failed');
    return response.json();
  },

  /**
   * 获取所有图片
   */
  async getImages() {
    const response = await fetch(`${BASE_URL}/images`);
    if (!response.ok) throw new Error('Failed to load images');
    return response.json();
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
  async saveAnnotations(imageId, annotationType, annotations) {
    const response = await fetch(`${BASE_URL}/annotate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        image_id: imageId,
        annotation_type: annotationType,
        annotations
      })
    });
    if (!response.ok) throw new Error('Failed to save annotations');
    return response.json();
  },

  /**
   * 启动模型微调
   */
  async startFineTune(modelPath, backbone, labelMap, taskType = 'classification', augment = false, augmentFactor = 5) {
    const response = await fetch(`${BASE_URL}/finetune`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        model_path: modelPath,
        backbone,
        label_map: labelMap,
        task_type: taskType,
        augment,
        augment_factor: augmentFactor
      })
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Failed to start fine-tuning');
    }
    return response.json();
  },

  /**
   * 视频上传接口
   */
  async uploadVideo(file) {
    const formData = new FormData();
    formData.append('file', file);
    const response = await fetch(`${BASE_URL}/upload-video`, {
      method: 'POST',
      body: formData
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Upload failed');
    }
    return response.json();
  },

  /**
   * 爬取视频接口
   */
  async crawlVideos(url) {
    const response = await fetch(`${BASE_URL}/crawl-video`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url })
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Crawl video failed');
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
    const response = await fetch(`${BASE_URL}/models`);
    if (!response.ok) throw new Error('Failed to load models');
    return response.json();
  },

  /**
   * 上传本地模型权重
   */
  async uploadModel(file) {
    const formData = new FormData();
    formData.append('file', file);
    const response = await fetch(`${BASE_URL}/upload-model`, {
      method: 'POST',
      body: formData
    });
    if (!response.ok) {
      const err = await response.json();
      throw new Error(err.detail || 'Model upload failed');
    }
    return response.json();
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

  /**
   * 获取所有视频任务历史及实时状态列表
   */
  async getVideoTasks() {
    const response = await fetch(`${BASE_URL}/video-tasks`);
    if (!response.ok) throw new Error('Failed to load video tasks');
    return response.json();
  },

  /**
   * 获取模型微调实时进度与状态
   */
  async getFineTuneStatus() {
    const response = await fetch(`${BASE_URL}/finetune/status`);
    if (!response.ok) throw new Error('Failed to load fine-tuning status');
    return response.json();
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
   * 智能主动学习（Active Learning）推荐未标注图像
   */
  async getActiveLearningRecommendations() {
    const response = await fetch(`${BASE_URL}/images/active-learning-recommend`, {
      method: 'POST'
    });
    if (!response.ok) throw new Error('Failed to fetch active learning recommendations');
    return response.json();
  }
};


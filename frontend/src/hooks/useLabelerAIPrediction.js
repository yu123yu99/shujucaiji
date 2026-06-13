import { useEffect, useState } from 'react';

import { runtimeConfig } from '../config/runtime';
import { apiService } from '../services/api';

export function useLabelerAIPrediction({
  selectedImage,
  taskType,
  setClassLabel,
  setBboxes,
  showToast
}) {
  const defaults = runtimeConfig.labelerDefaults;
  const [modelSource, setModelSource] = useState(defaults.modelSource);
  const [modelPath, setModelPath] = useState(defaults.modelPath);
  const [backbone, setBackbone] = useState(defaults.backbone);
  const [apiProvider, setApiProvider] = useState(defaults.apiProvider);
  const [aiLoading, setAiLoading] = useState(false);
  const [modelsList, setModelsList] = useState([]);

  useEffect(() => {
    const loadModels = async () => {
      try {
        const list = await apiService.getModels();
        setModelsList(list);
        if (list.length > 0) {
          const onnxModels = list.filter(m => m.filename.endsWith('.onnx'));
          const pthModels = list.filter(m => m.filename.endsWith('.pth') || m.filename.endsWith('.pt'));
          if (modelSource === 'onnx' && onnxModels.length > 0) {
            setModelPath(onnxModels[0].local_path);
          } else if (modelSource === 'pytorch' && pthModels.length > 0) {
            setModelPath(pthModels[0].local_path);
          }
        }
      } catch (err) {
        console.error("加载模型文件列表失败:", err);
      }
    };

    loadModels();
  }, [modelSource]);

  const handleAIPredict = async () => {
    if (!selectedImage) return;
    setAiLoading(true);
    showToast("云端/本地大模型 AI 推理进行中，请稍候...", "info");

    const extra = {};
    if (modelSource === 'api') extra.api_provider = apiProvider;
    if (modelSource === 'onnx') extra.model_path = modelPath;
    if (modelSource === 'pytorch') {
      extra.model_path = modelPath;
      extra.backbone = backbone;
    }

    try {
      const res = await apiService.predictPrelabel(selectedImage.id, modelSource, taskType, extra);

      if (taskType === 'classification') {
        setClassLabel(res.result.label);
        showToast(`AI 分类推荐标签为：${res.result.label}`, "success");
      } else {
        setBboxes(res.results.map(item => ({
          label: item.label,
          box: item.box,
          is_ai: true,
          confidence: item.confidence !== undefined ? item.confidence : 1.0
        })));
        showToast(`AI 辅助推理成功！已绘制 ${res.results.length} 个备选矩形框`, "success");
      }
    } catch (err) {
      showToast(`AI预标注出错: ${err.message}`, "error");
    } finally {
      setAiLoading(false);
    }
  };

  return {
    modelSource,
    setModelSource,
    modelPath,
    setModelPath,
    backbone,
    setBackbone,
    apiProvider,
    setApiProvider,
    aiLoading,
    modelsList,
    handleAIPredict
  };
}

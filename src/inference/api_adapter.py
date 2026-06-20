import base64
import json
import time
import re
import httpx
import threading
from typing import List, Dict, Any
from src.config.config_manager import ConfigManager
from src.config.annotation_tasks import (
    PREDICTION_CLASSIFICATION,
    PREDICTION_DETECTION,
    get_api_prediction_prompt,
)
from src.inference.base_adapter import BaseModelAdapter

class APIModelAdapter(BaseModelAdapter):
    """
    大模型 API 推理适配器。
    支持调用 OpenAI, Claude 或国内多模态大模型进行图像分类与目标检测预标注。
    所有 API 密匙、URL、模型名称等均从 ConfigManager 中动态读取，严禁硬编码。
    """
    # 共享的全局熔断状态机变量，防并发请求雪崩堆积工作线程
    _failure_count = 0
    _circuit_state = "closed"   # closed, open, half-open
    _last_state_change = 0.0
    _circuit_lock = threading.Lock()
    
    def __init__(self, config_manager: ConfigManager, provider: str = None):
        self.config = config_manager
        # 获取首选的API提供商，默认为配置中的 default_provider
        self.provider = provider or self.config.get("models.api.default_provider", "openai")
        
        # 读取对应提供商的配置
        self.base_url = self.config.get(f"models.api.{self.provider}.base_url")
        self.api_key = self.config.get(f"models.api.{self.provider}.api_key")
        self.model_name = self.config.get(f"models.api.{self.provider}.model_name")
        
        # 从配置中加载限流和指数退避参数，严禁硬编码
        self.max_retries = int(self.config.get("models.api.rate_limit.max_retries", 4))
        self.backoff_factor = float(self.config.get("models.api.rate_limit.backoff_factor", 2.0))
        self.initial_delay_seconds = float(self.config.get("models.api.rate_limit.initial_delay_seconds", 1.5))
        self.request_delay_seconds = float(self.config.get("models.api.rate_limit.request_delay_seconds", 0.8))
        
        # 从配置中加载熔断机制参数，严禁硬编码
        self.circuit_threshold = int(self.config.get("models.api.rate_limit.circuit_threshold", 5))
        self.circuit_timeout = float(self.config.get("models.api.rate_limit.circuit_timeout", 60.0))
        
        # 记录上一次请求的时间戳，用于限流强制间隔
        self._last_request_time = 0.0
        # 限流同步锁，规避高频多进程/多线程预标注场景下的限流穿透竞态条件
        self._limiter_lock = threading.Lock()
        
        if not self.api_key or self.api_key.startswith("YOUR_"):
            # 仅作警告，如果用户未配置则在调用时抛出
            print(f"Warning: API Key for {self.provider} is not configured or using placeholders.")

    def _image_to_base64(self, image_path: str) -> str:
        with open(image_path, "rb") as image_file:
            return base64.b64encode(image_file.read()).decode('utf-8')

    def _extract_json_block(self, text: str, is_array: bool = False) -> str:
        """
        健壮地从大模型返回的带有噪点的文本中提取 JSON 块。
        支持 markdown 代码块标记，或者根据 { } [ ] 的边界提取。
        """
        # 尝试匹配 ```json ... ``` 或 ``` ... ``` 结构
        markdown_pattern = r"```(?:json)?\s*([\s\S]*?)```"
        match = re.search(markdown_pattern, text)
        if match:
            return match.group(1).strip()
            
        # 如果没有 markdown 代码块标记，尝试根据 is_array 寻找最外层边界
        if is_array:
            start = text.find('[')
            end = text.rfind(']')
            if start != -1 and end != -1 and end > start:
                return text[start:end+1].strip()
        else:
            start = text.find('{')
            end = text.rfind('}')
            if start != -1 and end != -1 and end > start:
                return text[start:end+1].strip()
                
        # 降级：如果实在找不出，原样返回，交给 loads 处理（由外层捕获并回退）
        return text.strip()

    def _call_api(self, payload: dict) -> str:
        if not self.api_key:
            raise ValueError(f"API Key for {self.provider} is not set in config.")
            
        # 1. 熔断判定（受类级 _circuit_lock 锁保护）
        with self._circuit_lock:
            now = time.time()
            if APIModelAdapter._circuit_state == "open":
                # 检查是否冷却超时，如果是则切换为 half-open 试探状态
                if now - APIModelAdapter._last_state_change >= self.circuit_timeout:
                    APIModelAdapter._circuit_state = "half-open"
                    APIModelAdapter._last_state_change = now
                    print(f"[API INFO] Circuit breaker entered HALF-OPEN state for provider {self.provider}. Trying a single test request.")
                else:
                    remaining = self.circuit_timeout - (now - APIModelAdapter._last_state_change)
                    raise RuntimeError(f"Circuit breaker is OPEN. API requests for {self.provider} are blocked. Remaining block time: {remaining:.1f}s.")
            
        # 2. 速率限制：强制请求之间的最小时间间隔，采用同步锁，防止多线程瞬间触发 TPM/RPM 限制
        with self._limiter_lock:
            now = time.time()
            elapsed = now - self._last_request_time
            if elapsed < self.request_delay_seconds:
                sleep_time = self.request_delay_seconds - elapsed
                time.sleep(sleep_time)
            self._last_request_time = time.time()
            
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }
        
        # 3. 带指数退避的自动重试机制
        current_delay = self.initial_delay_seconds
        last_exception = None
        success = False
        response_content = ""
        
        for attempt in range(self.max_retries + 1):
            try:
                self._last_request_time = time.time()
                with httpx.Client(timeout=30.0) as client:
                    response = client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
                    response.raise_for_status()
                    res_data = response.json()
                    response_content = res_data["choices"][0]["message"]["content"]
                    success = True
                    break
            except Exception as e:
                last_exception = e
                if attempt < self.max_retries:
                    print(f"[API WARN] Call failed ({self.provider}), retrying ({attempt + 1}/{self.max_retries})... Delay: {current_delay}s. Error: {e}")
                    time.sleep(current_delay)
                    current_delay *= self.backoff_factor
                else:
                    break
                    
        # 4. 更新熔断状态机状态
        with self._circuit_lock:
            now = time.time()
            if success:
                # 调用成功，重置失败次数
                APIModelAdapter._failure_count = 0
                if APIModelAdapter._circuit_state == "half-open":
                    APIModelAdapter._circuit_state = "closed"
                    APIModelAdapter._last_state_change = now
                    print(f"[API INFO] Circuit breaker recovered to CLOSED state for provider {self.provider} (Successful call).")
            else:
                # 调用失败，连续失败次数累加
                APIModelAdapter._failure_count += 1
                # 如果失败次数达到阈值，或者当前本就处于 half-open 状态（试探失败），立即熔断
                if APIModelAdapter._failure_count >= self.circuit_threshold or APIModelAdapter._circuit_state == "half-open":
                    APIModelAdapter._circuit_state = "open"
                    APIModelAdapter._last_state_change = now
                    print(f"[API ERROR] Circuit breaker tripped to OPEN state for provider {self.provider}. Failure count: {APIModelAdapter._failure_count}. Block duration: {self.circuit_timeout}s.")
                    
        if not success:
            raise RuntimeError(f"Failed to query multimodal LLM API ({self.provider}) after {self.max_retries} retries: {last_exception}")
            
        return response_content

    def _call_multimodal_api(self, prompt: str, image_base64: str) -> str:
        payload = {
            "model": self.model_name,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{image_base64}"
                            }
                        }
                    ]
                }
            ],
            "temperature": 0.1
        }
        return self._call_api(payload)

    def call_text_api(self, prompt: str) -> str:
        """
        利用大模型 API 执行纯文本生成
        """
        payload = {
            "model": self.model_name,
            "messages": [
                {
                    "role": "user",
                    "content": prompt
                }
            ],
            "temperature": 0.1
        }
        return self._call_api(payload)

    def predict_classification(self, image_path: str) -> Dict[str, Any]:
        """
        利用大模型对图像进行分类
        """
        image_base64 = self._image_to_base64(image_path)
        prompt = get_api_prediction_prompt(PREDICTION_CLASSIFICATION)
        response_text = self._call_multimodal_api(prompt, image_base64)
        
        try:
            # 引入正则健壮抽取，规避大模型输出噪点文本引发的 loads 崩溃
            cleaned_text = self._extract_json_block(response_text, is_array=False)
            result = json.loads(cleaned_text)
            return {
                "label": result.get("label", "unknown"),
                "confidence": float(result.get("confidence", 0.9))
            }
        except Exception as e:
            # 降级返回
            print(f"Error parsing API response: {e}. Raw response: {response_text}")
            return {"label": "error_parsing", "confidence": 0.0}

    def predict_detection(self, image_path: str) -> List[Dict[str, Any]]:
        """
        利用大模型提取目标框 (画框)
        """
        image_base64 = self._image_to_base64(image_path)
        prompt = get_api_prediction_prompt(PREDICTION_DETECTION)
        response_text = self._call_multimodal_api(prompt, image_base64)
        
        try:
            # 引入正则健壮抽取，规避大模型输出噪点文本引发的 loads 崩溃
            cleaned_text = self._extract_json_block(response_text, is_array=True)
            results = json.loads(cleaned_text)
            
            validated_results = []
            for item in results:
                # 校验格式
                if "label" in item and "box" in item and len(item["box"]) == 4:
                    validated_results.append({
                        "label": str(item["label"]),
                        "confidence": float(item.get("confidence", 0.85)),
                        # 确保是浮点数列表
                        "box": [float(c) for c in item["box"]]
                    })
            return validated_results
        except Exception as e:
            print(f"Error parsing API object object detection response: {e}. Raw response: {response_text}")
            return []

    def predict_caption(self, image_path: str, custom_prompt: str = None) -> str:
        """
        利用大模型对图像进行详细描述 (Caption)
        """
        image_base64 = self._image_to_base64(image_path)
        prompt = custom_prompt or self.config.get("models.api.prompts.caption", "Describe this image in detail. Be objective and concise.")
        response_text = self._call_multimodal_api(prompt, image_base64)
        return response_text.strip()

    def predict_vqa(self, image_path: str, question: str, custom_prompt: str = None) -> str:
        """
        利用大模型进行视觉问答对生成 (VQA)
        """
        image_base64 = self._image_to_base64(image_path)
        base_prompt = custom_prompt or self.config.get("models.api.prompts.vqa", "Based on the image, answer this question: {question}")
        prompt = base_prompt.format(question=question) if "{question}" in base_prompt else f"{base_prompt} Question: {question}"
        response_text = self._call_multimodal_api(prompt, image_base64)
        return response_text.strip()

    def predict_multi_classification(self, image_path: str, custom_prompt: str = None) -> List[str]:
        """
        利用大模型对图像提取多个匹配类别标签 (Multi-label classification)
        """
        image_base64 = self._image_to_base64(image_path)
        prompt = custom_prompt or self.config.get("models.api.prompts.multi_classification", "Analyze the image and return a JSON list of all matching category labels. Format: [\"label1\", \"label2\"]")
        response_text = self._call_multimodal_api(prompt, image_base64)
        try:
            cleaned_text = self._extract_json_block(response_text, is_array=True)
            labels = json.loads(cleaned_text)
            if isinstance(labels, list):
                return [str(l).strip() for l in labels]
            return []
        except Exception as e:
            print(f"Error parsing API multi classification response: {e}. Raw response: {response_text}")
            return []

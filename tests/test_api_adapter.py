import os
import time
import pytest
from unittest.mock import MagicMock, patch
import httpx
from src.config.config_manager import ConfigManager
from src.inference.api_adapter import APIModelAdapter

TEST_CONFIG_PATH = "config.yaml"

@pytest.fixture
def test_config():
    """获取测试配置单例，并将其参数清干净以防硬编码干扰"""
    mgr = ConfigManager(TEST_CONFIG_PATH)
    # 为测试配置特定的熔断参数：2次失败即熔断，0.2秒后冷却
    mgr.set("models.api.rate_limit.circuit_threshold", 2)
    mgr.set("models.api.rate_limit.circuit_timeout", 0.2)
    mgr.set("models.api.rate_limit.max_retries", 1)
    mgr.set("models.api.rate_limit.initial_delay_seconds", 0.01)
    mgr.set("models.api.rate_limit.request_delay_seconds", 0.01)
    # 强制将 API Key 设定为非占位符，以便可以通过初始化校验
    mgr.set("models.api.openai.api_key", "sk-mockkeyforcircuitbreakercheck")
    mgr.set("models.api.openai.base_url", "https://api.openai.com/v1")
    mgr.set("models.api.openai.model_name", "gpt-4o")
    mgr.set("models.api.default_provider", "openai")
    return mgr

def test_extract_json_block(test_config):
    """测试 _extract_json_block 的各种噪点解析情况"""
    adapter = APIModelAdapter(test_config)
    
    # 1. 带 markdown 标记的标准 JSON
    raw_md = "```json\n{\"label\": \"cat\", \"confidence\": 0.99}\n```"
    assert adapter._extract_json_block(raw_md, is_array=False) == "{\"label\": \"cat\", \"confidence\": 0.99}"
    
    # 2. 带噪点的 markdown 标记
    raw_noise_md = "Here is the result:\n```\n[\n  {\"label\": \"dog\"}\n]\n```\nHope it helps!"
    assert adapter._extract_json_block(raw_noise_md, is_array=True) == "[\n  {\"label\": \"dog\"}\n]"
    
    # 3. 无 markdown 标记但有前后噪点
    raw_noise_text = "Analysis shows {\"label\": \"car\", \"confidence\": 0.8} with high certainty."
    assert adapter._extract_json_block(raw_noise_text, is_array=False) == "{\"label\": \"car\", \"confidence\": 0.8}"

@patch("httpx.Client")
def test_circuit_breaker_flow(mock_client_class, test_config):
    """
    测试 APIModelAdapter 完整的熔断生命周期：
    Closed -> Open -> Half-Open -> Closed / Open
    """
    # 重置 APIModelAdapter 的全局类变量状态
    APIModelAdapter._failure_count = 0
    APIModelAdapter._circuit_state = "closed"
    APIModelAdapter._last_state_change = 0.0
    
    # 模拟 httpx.Client 实例
    mock_client = MagicMock()
    mock_client_class.return_value.__enter__.return_value = mock_client
    
    # 模拟请求失败响应
    mock_client.post.side_effect = Exception("Connection Refused")
    
    adapter = APIModelAdapter(test_config)
    
    # 1. 第一阶段：正常状态下 (CLOSED)，调用失败 1 次
    with pytest.raises(RuntimeError) as exc_info:
        adapter._call_multimodal_api("hello", "mock_base64_data")
    assert "Failed to query multimodal LLM API" in str(exc_info.value)
    assert APIModelAdapter._circuit_state == "closed"
    assert APIModelAdapter._failure_count == 1
    
    # 2. 第二阶段：再次调用失败，连续失败 2 次（达到 threshold），状态转为 OPEN
    with pytest.raises(RuntimeError):
        adapter._call_multimodal_api("hello", "mock_base64_data")
    assert APIModelAdapter._circuit_state == "open"
    assert APIModelAdapter._failure_count == 2
    
    # 3. 第三阶段：处于 OPEN 状态时，直接拦截请求，不应发起网络调用
    mock_client.post.reset_mock()
    with pytest.raises(RuntimeError) as exc_info:
        adapter._call_multimodal_api("hello", "mock_base64_data")
    assert "Circuit breaker is OPEN" in str(exc_info.value)
    # 确保没有发生真实的 post 网络调用
    mock_client.post.assert_not_called()
    
    # 4. 第四阶段：等待冷却时间 (0.2s) 过去，再次请求进入 HALF-OPEN 状态并试探成功，状态转回 CLOSED
    time.sleep(0.25)
    
    # 模拟请求成功响应
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "choices": [{
            "message": {
                "content": "{\"label\": \"success\"}"
            }
        }]
    }
    mock_client.post.side_effect = None
    mock_client.post.return_value = mock_response
    
    # 触发请求，熔断器应当进入 half-open 并试探成功，最终恢复 closed
    res = adapter._call_multimodal_api("hello", "mock_base64_data")
    assert res == "{\"label\": \"success\"}"
    assert APIModelAdapter._circuit_state == "closed"
    assert APIModelAdapter._failure_count == 0

@patch("httpx.Client")
def test_circuit_breaker_half_open_failure(mock_client_class, test_config):
    """
    测试在 HALF-OPEN 状态下如果请求失败，应该立刻重新切回 OPEN，且不需要等到达到 threshold 计数。
    """
    # 初始化状态为 open
    APIModelAdapter._failure_count = 2
    APIModelAdapter._circuit_state = "open"
    APIModelAdapter._last_state_change = time.time() - 0.5  # 模拟已过去 0.5 秒，超时冷却已满
    
    mock_client = MagicMock()
    mock_client_class.return_value.__enter__.return_value = mock_client
    mock_client.post.side_effect = Exception("Post half-open failure")
    
    adapter = APIModelAdapter(test_config)
    
    # 在已经冷却的 open 状态下发起请求，应当引发 half-open 试探，由于失败，直接跳回 open
    with pytest.raises(RuntimeError):
        adapter._call_multimodal_api("hello", "mock_base64_data")
        
    assert APIModelAdapter._circuit_state == "open"
    # 失败计数会累加
    assert APIModelAdapter._failure_count > 0

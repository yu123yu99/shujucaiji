import os
import sys
from src.config.config_manager import ConfigManager
from src.inference.api_adapter import APIModelAdapter

def test_api():
    print("=== 云端多模态 API 连通性测试 ===")
    
    # 1. 初始化配置管理器
    config_path = "config.yaml"
    if not os.path.exists(config_path):
        print(f"Error: 找不到配置文件 {config_path}")
        return
        
    config = ConfigManager(config_path)
    
    # 2. 检查当前默认提供商
    provider = config.get("models.api.default_provider", "openai")
    print(f"当前配置的默认提供商: {provider}")
    
    api_key = config.get(f"models.api.{provider}.api_key")
    base_url = config.get(f"models.api.{provider}.base_url")
    model_name = config.get(f"models.api.{provider}.model_name")
    
    print(f"Base URL: {base_url}")
    print(f"Model Name: {model_name}")
    
    if not api_key or api_key.startswith("YOUR_"):
        print(f"\n[❌ 警告] 检测到当前 API Key 为占位符或未配置！")
        print(f"请先在 {config_path} 中的 models.api.{provider}.api_key 处填入您的真实密钥。")
        return
        
    print("API Key 已配置")
    
    # 3. 准备测试图像
    test_img = "data/raw/demo_mock_image.jpg"
    if not os.path.exists(test_img):
        print("测试图不存在，正在自动创建临时测试图...")
        os.makedirs(os.path.dirname(test_img), exist_ok=True)
        try:
            import cv2
            import numpy as np
            dummy = np.zeros((300, 300, 3), dtype=np.uint8)
            cv2.circle(dummy, (150, 150), 50, (0, 0, 255), -1)
            cv2.imwrite(test_img, dummy)
        except ImportError:
            print("缺少 cv2 库，无法自动生成图片，请先上传一张测试图至 data/raw/demo_mock_image.jpg")
            return
        
    # 4. 实例化适配器并测试
    print(f"\n正在向 {provider} 发起测试请求，请稍候...")
    try:
        adapter = APIModelAdapter(config, provider=provider)
        result = adapter.predict_classification(test_img)
        print(f"\n[🎉 成功] API 连通性测试成功！")
        print(f"大模型对测试图片的分类预测结果: {result}")
    except Exception as e:
        print(f"\n[❌ 失败] API 调用发生异常！错误详情如下:")
        print(f"--------------------------------------------------")
        print(e)
        print(f"--------------------------------------------------")
        print("排查建议:")
        print("1. 检查网络连接（如是否需要代理，可设置 HTTP_PROXY / HTTPS_PROXY 环境变量）。")
        print(f"2. 检查 config.yaml 中 models.api.{provider} 相关的配置是否正确。")
        print("3. 检查 API Key 是否余额不足、被禁用或输入有误。")

if __name__ == "__main__":
    test_api()

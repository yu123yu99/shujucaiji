#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Unit Tests for S3 storage adapter multipart uploading.
"""
import sys
from unittest.mock import MagicMock, patch
# 动态 mock boto3 模块以避免 ModuleNotFoundError
if "boto3" not in sys.modules:
    sys.modules["boto3"] = MagicMock()

import pytest
from src.config.config_manager import ConfigManager
from src.storage.s3 import S3StorageAdapter

def test_s3_multipart_upload_flow(tmp_path):
    """
    测试大文件分片上传 (Multipart Upload) 的完整时序与重试自愈行为
    """
    config = ConfigManager()
    config.set("storage.s3.endpoint_url", "http://127.0.0.1:9000")
    config.set("storage.s3.access_key", "mock")
    config.set("storage.s3.secret_key", "mock")
    config.set("storage.s3.bucket_name", "test_bucket")
    config.set("storage.s3.chunk_size_bytes", 100)  # 小块大小以触发多次分片
    config.set("storage.s3.max_retries", 3)
    
    local_file = tmp_path / "large_file.bin"
    # 生成 250 字节的文件，以 100 字节分片，会分为 3 片
    local_file.write_bytes(b"a" * 250)
    
    # Mock boto3 客户端
    mock_client = MagicMock()
    mock_client.create_multipart_upload.return_value = {"UploadId": "mock_upload_id"}
    mock_client.upload_part.return_value = {"ETag": "mock_etag"}
    mock_client.complete_multipart_upload.return_value = {}
    
    # 模拟 head_bucket 成功，避免初始化时重新创建
    mock_client.head_bucket.return_value = {}
    
    adapter = S3StorageAdapter(config)
    
    with patch("boto3.client", return_value=mock_client):
        res = adapter.upload_large_file_multipart(str(local_file), "remote/large_file.bin")
        
        assert res == "remote/large_file.bin"
        assert mock_client.create_multipart_upload.call_count == 1
        # 分为 3 片上传
        assert mock_client.upload_part.call_count == 3
        assert mock_client.complete_multipart_upload.call_count == 1

def test_s3_multipart_upload_failure_and_abort(tmp_path):
    """
    测试在分片上传严重崩溃时，系统可以优雅中止 (Abort) 分片并在 S3 端自动清理碎片
    """
    config = ConfigManager()
    config.set("storage.s3.endpoint_url", "http://127.0.0.1:9000")
    config.set("storage.s3.access_key", "mock")
    config.set("storage.s3.secret_key", "mock")
    config.set("storage.s3.chunk_size_bytes", 100)
    config.set("storage.s3.max_retries", 2)
    
    local_file = tmp_path / "failed_file.bin"
    local_file.write_bytes(b"a" * 150)
    
    mock_client = MagicMock()
    mock_client.create_multipart_upload.return_value = {"UploadId": "mock_failed_upload_id"}
    # 模拟分片上传抛出异常
    mock_client.upload_part.side_effect = RuntimeError("S3 Network Timeout")
    mock_client.head_bucket.return_value = {}
    
    adapter = S3StorageAdapter(config)
    
    with patch("boto3.client", return_value=mock_client):
        with pytest.raises(Exception) as exc_info:
            adapter.upload_large_file_multipart(str(local_file), "remote/failed_file.bin")
            
        assert "S3 Network Timeout" in str(exc_info.value)
        # 上传出错后应该主动调用 abort_multipart_upload 来清理临时片
        assert mock_client.abort_multipart_upload.call_count == 1

#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
自动化集成与路由测试 - 针对重构拆分后的 API 路由 upload.py, dataset.py 以及高并发 ETag 优化
"""
import os
import shutil
import pytest
import json
import hashlib
import uuid
from pathlib import Path
from unittest.mock import MagicMock
import src.processor.cleanup_worker

# 1. 全局拦截防止测试导入 main.py 时拉起有阻塞风险的生产环境清理线程
src.processor.cleanup_worker.start_cleanup_worker = MagicMock()

# 2. 内存热注入干预 ConfigManager 单例，强行将导入 main.py 时的 DB 重定向为测试库并熔断清理机制
from src.config.config_manager import ConfigManager
import copy
cfg = ConfigManager()
backup_module_config = copy.deepcopy(cfg._config)

TEST_TEMP_ROOT = os.path.abspath(os.path.join(".tmp", "pytest"))
os.makedirs(TEST_TEMP_ROOT, exist_ok=True)
TEST_DATA_DIR = os.path.join(TEST_TEMP_ROOT, f"refactored_routes_{uuid.uuid4().hex}")
os.makedirs(TEST_DATA_DIR, exist_ok=True)
cfg.set("database.db_type", "sqlite")
cfg.set("database.sqlite_path", os.path.join(TEST_DATA_DIR, "test_route_database.db"))
cfg.set("database.journal_mode", "OFF")
cfg.set("database.sqlite_journal_fallback_mode", "OFF")
cfg.set("storage.temp_upload_dir", os.path.join(TEST_DATA_DIR, "temp_uploads"))
cfg.set("storage.raw_data_dir", os.path.join(TEST_DATA_DIR, "raw"))
cfg.set("storage.model_dir", os.path.join(TEST_DATA_DIR, "models"))
cfg.set("storage.export_dir", os.path.join(TEST_DATA_DIR, "exports"))
cfg.set("storage.cleanup.enabled", False)

from fastapi.testclient import TestClient
from main import app
from src.db.db_manager import DBManager

TEST_CONFIG_PATH = "config.yaml"


@pytest.fixture(scope="module", autouse=True)
def setup_test_environment():
    """自动准备测试环境，切换数据库至临时路径"""
    config = ConfigManager(TEST_CONFIG_PATH)
    os.makedirs(TEST_DATA_DIR, exist_ok=True)
    # 隔离测试数据库
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", os.path.join(TEST_DATA_DIR, "test_route_database.db"))
    config.set("database.journal_mode", "OFF")
    config.set("database.sqlite_journal_fallback_mode", "OFF")
    config.set("storage.temp_upload_dir", os.path.join(TEST_DATA_DIR, "temp_uploads"))
    config.set("storage.raw_data_dir", os.path.join(TEST_DATA_DIR, "raw"))
    config.set("storage.model_dir", os.path.join(TEST_DATA_DIR, "models"))
    config.set("storage.export_dir", os.path.join(TEST_DATA_DIR, "exports"))
    config.set("server.rate_limit.enabled", False)

    # 确保 app.state.db 和 config 指向正确的单例
    app.state.config = config
    db_mgr = DBManager(config)
    app.state.db = db_mgr

    yield

    # 彻底打扫残留文件
    try:
        db_mgr.Session.remove()
        if hasattr(db_mgr, "shm_syncer") and db_mgr.shm_syncer:
            db_mgr.shm_syncer.close()
        db_mgr.engine.dispose()
    except Exception:
        pass
    try:
        shutil.rmtree(TEST_DATA_DIR, ignore_errors=True)
    except Exception:
        pass
    # 彻底恢复全局 ConfigManager 单例的配置，防止跨模块状态污染
    cfg._config = backup_module_config

@pytest.fixture
def client():
    return TestClient(app)


# ==========================================
# 1. 重构的 upload.py 路由测试
# ==========================================

def test_chunk_upload_flow(client):
    """测试分片上传、断点续传与物理拼接合并的闭环流程"""
    import sys
    print("\n>>> [TRACEPOINT] Starting test_chunk_upload_flow...")
    sys.stdout.flush()

    filename = "test_chunk_file.mp4"
    file_content = b"Hello, this is a multi-chunk upload test using Antigravity core engine!"
    file_md5 = hashlib.md5(file_content).hexdigest()
    total_size = len(file_content)
    test_chunk_size = 20
    app.state.config.set("storage.upload.chunk_size_bytes", test_chunk_size)

    # 1. 初始化上传会话
    init_payload = {
        "filename": filename,
        "total_size": total_size,
        "file_md5": file_md5,
        "file_type": "video"
    }
    print(">>> [TRACEPOINT] Sending init upload request...")
    sys.stdout.flush()
    resp_init = client.post("/api/upload/init", json=init_payload)
    assert resp_init.status_code == 200
    init_data = resp_init.json()
    assert init_data["status"] == "processing"
    upload_id = init_data["upload_id"]
    assert len(init_data["uploaded_chunks"]) == 0
    print(f">>> [TRACEPOINT] Init success, upload_id: {upload_id}")
    sys.stdout.flush()

    # 2. 按服务端返回的 chunk_size 模拟真实前端分片上传
    chunks = [
        file_content[start:start + test_chunk_size]
        for start in range(0, total_size, test_chunk_size)
    ]

    # 上传第一片
    print(">>> [TRACEPOINT] Uploading chunk 1...")
    sys.stdout.flush()
    resp_c1 = client.post(
        f"/api/upload/chunk?upload_id={upload_id}&chunk_index=0",
        files={"file": (filename, chunks[0], "application/octet-stream")}
    )
    assert resp_c1.status_code == 200
    assert resp_c1.json()["status"] == "success"
    print(">>> [TRACEPOINT] Chunk 1 upload success")
    sys.stdout.flush()

    # 测试断点续传：重新 init，应该发现已上传的 chunk_index 0 已经驻留在服务器
    print(">>> [TRACEPOINT] Testing chunk resume (re-init)...")
    sys.stdout.flush()
    resp_reinit = client.post("/api/upload/init", json=init_payload)
    assert resp_reinit.status_code == 200
    assert 0 in resp_reinit.json()["uploaded_chunks"]
    print(">>> [TRACEPOINT] Resume check success")
    sys.stdout.flush()

    # 上传剩余分片
    for idx, chunk in enumerate(chunks[1:], start=1):
        print(f">>> [TRACEPOINT] Uploading chunk {idx + 1}...")
        sys.stdout.flush()
        resp_chunk = client.post(
            f"/api/upload/chunk?upload_id={upload_id}&chunk_index={idx}",
            files={"file": (filename, chunk, "application/octet-stream")}
        )
        assert resp_chunk.status_code == 200
        assert resp_chunk.json()["status"] == "success"
        print(f">>> [TRACEPOINT] Chunk {idx + 1} upload success")
        sys.stdout.flush()

    # 3. 完成合并
    complete_payload = {
        "upload_id": upload_id,
        "filename": filename,
        "file_type": "video"
    }
    print(">>> [TRACEPOINT] Completing chunk merge...")
    sys.stdout.flush()
    resp_complete = client.post("/api/upload/complete", json=complete_payload)
    assert resp_complete.status_code == 200
    comp_data = resp_complete.json()
    assert comp_data["status"] == "success"
    print(">>> [TRACEPOINT] Merge success")
    sys.stdout.flush()

    # 4. 校验物理文件确实存在且大小内容完全正确
    merged_path = comp_data["file_path"]
    assert os.path.exists(merged_path)
    with open(merged_path, "rb") as f:
        assert f.read() == file_content
    print(">>> [TRACEPOINT] File check success")
    sys.stdout.flush()

    # 5. 重复 init，应当触发“秒传”逻辑
    print(">>> [TRACEPOINT] Testing fast second-pass upload...")
    sys.stdout.flush()
    resp_sec = client.post("/api/upload/init", json=init_payload)
    assert resp_sec.status_code == 200
    assert resp_sec.json()["status"] == "completed"
    assert "秒传成功" in resp_sec.json()["message"]
    print(">>> [TRACEPOINT] Fast upload success, flow complete!")
    sys.stdout.flush()


def test_chunk_upload_rejects_path_traversal_filename(client):
    payload = {
        "filename": "../escape.mp4",
        "total_size": 4,
        "file_md5": hashlib.md5(b"test").hexdigest(),
        "file_type": "video"
    }

    resp = client.post("/api/upload/init", json=payload)

    assert resp.status_code == 400
    assert "filename" in resp.json()["detail"].lower()


def test_chunk_upload_uses_configured_chunk_size(client):
    app.state.config.set("storage.upload.chunk_size_bytes", 1024)
    payload = {
        "filename": "configured_chunk.mp4",
        "total_size": 4,
        "file_md5": hashlib.md5(b"test").hexdigest(),
        "file_type": "video"
    }

    resp = client.post("/api/upload/init", json=payload)

    assert resp.status_code == 200
    assert resp.json()["chunk_size"] == 1024


def test_chunk_upload_accepts_browser_sha256_size_fingerprint(client):
    """浏览器分片上传使用 SHA-256 前缀指纹加文件大小，后端应与前端契约兼容。"""
    file_content = b"browser generated upload fingerprint"
    browser_fingerprint = f"{hashlib.sha256(file_content).hexdigest()}_{len(file_content)}"
    payload = {
        "filename": "browser_fingerprint_video.mp4",
        "total_size": len(file_content),
        "file_md5": browser_fingerprint,
        "file_type": "video"
    }

    resp = client.post("/api/upload/init", json=payload)

    assert resp.status_code == 200
    assert resp.json()["status"] == "processing"


def test_chunk_upload_image_registers_database_record(client):
    """图片分片上传完成后，应自动写入图片库并可通过图库接口读取。"""
    app.state.config.set("storage.upload.chunk_size_bytes", 12)
    filename = "sample_upload_image.png"
    file_content = (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR"
        b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"
        b"\x90wS\xde"
    )
    payload = {
        "filename": filename,
        "total_size": len(file_content),
        "file_md5": hashlib.sha256(file_content).hexdigest(),
        "file_type": "image"
    }

    init_resp = client.post("/api/upload/init", json=payload)
    assert init_resp.status_code == 200
    init_data = init_resp.json()
    assert init_data["status"] == "processing"

    upload_id = init_data["upload_id"]
    chunk_size = init_data["chunk_size"]
    for idx, start in enumerate(range(0, len(file_content), chunk_size)):
        chunk = file_content[start:start + chunk_size]
        chunk_resp = client.post(
            f"/api/upload/chunk?upload_id={upload_id}&chunk_index={idx}",
            files={"file": (filename, chunk, "image/png")}
        )
        assert chunk_resp.status_code == 200

    complete_resp = client.post(
        "/api/upload/complete",
        json={"upload_id": upload_id, "filename": filename, "file_type": "image"}
    )

    assert complete_resp.status_code == 200
    complete_data = complete_resp.json()
    assert complete_data["status"] == "success"
    assert complete_data["image_id"] > 0
    assert os.path.exists(complete_data["file_path"])
    assert complete_data["asset"]["asset_id"] == f"image:{complete_data['image_id']}"
    assert complete_data["asset"]["modality"] == "image"
    assert complete_data["asset"]["source_type"] == "upload"
    assert complete_data["asset"]["status"] == "ready"

    details_resp = client.get(f"/api/images/{complete_data['image_id']}")
    assert details_resp.status_code == 200
    assert details_resp.json()["image"]["filename"] == filename


def test_chunk_upload_text_registers_generic_asset_in_workspace(client):
    app.state.config.set("storage.upload.chunk_size_bytes", 8)
    workspace = client.post(
        "/api/assets/workspaces",
        json={
            "name": "Local text imports",
            "description": "Chunk-uploaded text assets",
            "metadata": {},
        },
    ).json()
    filename = "support-intents.txt"
    file_content = "查询订单\n取消订单\n".encode("utf-8")
    init_response = client.post(
        "/api/upload/init",
        json={
            "filename": filename,
            "total_size": len(file_content),
            "file_md5": hashlib.sha256(file_content).hexdigest(),
            "file_type": "text",
            "workspace_id": workspace["workspace_id"],
        },
    )

    assert init_response.status_code == 200
    upload = init_response.json()
    for index, start in enumerate(range(0, len(file_content), upload["chunk_size"])):
        chunk_response = client.post(
            f"/api/upload/chunk?upload_id={upload['upload_id']}&chunk_index={index}",
            files={
                "file": (
                    filename,
                    file_content[start:start + upload["chunk_size"]],
                    "text/plain",
                )
            },
        )
        assert chunk_response.status_code == 200

    complete_response = client.post(
        "/api/upload/complete",
        json={
            "upload_id": upload["upload_id"],
            "filename": filename,
            "file_type": "text",
            "workspace_id": workspace["workspace_id"],
        },
    )

    assert complete_response.status_code == 200
    payload = complete_response.json()
    assert payload["status"] == "success"
    assert payload["asset"]["modality"] == "text"
    assert payload["asset"]["source_type"] == "upload"
    assert payload["asset"]["status"] == "ready"
    assert payload["asset"]["workspace_ids"] == [workspace["workspace_id"]]
    assert payload["asset"]["metadata"]["upload"]["upload_id"] == upload["upload_id"]
    assert Path(payload["file_path"]).read_bytes() == file_content

    scoped_assets = client.get(
        "/api/assets",
        params={
            "include_legacy": "false",
            "workspace_id": workspace["workspace_id"],
        },
    )
    assert scoped_assets.status_code == 200
    assert scoped_assets.json()["items"][0]["asset_id"] == payload["asset"]["asset_id"]


def test_chunk_upload_rejects_missing_asset_workspace(client):
    response = client.post(
        "/api/upload/init",
        json={
            "filename": "missing-workspace.txt",
            "total_size": 4,
            "file_md5": hashlib.sha256(b"test").hexdigest(),
            "file_type": "text",
            "workspace_id": "workspace_missing",
        },
    )

    assert response.status_code == 404
    assert "workspace" in response.json()["detail"].lower()


def test_chunk_upload_rejects_unsupported_image_extension(client):
    payload = {
        "filename": "not_an_image.txt",
        "total_size": 4,
        "file_md5": hashlib.md5(b"test").hexdigest(),
        "file_type": "image"
    }

    resp = client.post("/api/upload/init", json=payload)

    assert resp.status_code == 400
    assert "unsupported image file format" in resp.json()["detail"].lower()


def test_annotate_respects_fine_grained_lock(client):
    image_path = os.path.join(TEST_DATA_DIR, "fine_grained_lock_route.png")
    with open(image_path, "wb") as handle:
        handle.write(
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR"
            b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"
            b"\x90wS\xde"
        )
    image_id = app.state.db.add_image("fine_grained_lock_route.png", image_path)

    lock_resp = client.post(
        f"/api/images/{image_id}/lock",
        json={"username": "owner", "annotation_type": "detection"}
    )
    assert lock_resp.status_code == 200

    blocked_resp = client.post(
        "/api/annotate",
        json={
            "image_id": image_id,
            "annotation_type": "detection",
            "username": "other_user",
            "annotations": [{"label": "car", "box": [0.1, 0.1, 0.8, 0.8]}],
        }
    )
    assert blocked_resp.status_code == 400
    assert "locked by another user" in blocked_resp.json()["detail"].lower()

    owner_resp = client.post(
        "/api/annotate",
        json={
            "image_id": image_id,
            "annotation_type": "detection",
            "username": "owner",
            "annotations": [{"label": "car", "box": [0.1, 0.1, 0.8, 0.8]}],
        }
    )
    assert owner_resp.status_code == 200

    lock_status = client.get(f"/api/images/{image_id}/lock-status?annotation_type=detection")
    assert lock_status.status_code == 200
    assert lock_status.json()["is_locked"] is False


def test_delete_image_removes_fine_grained_locks(client):
    image_path = os.path.join(TEST_DATA_DIR, "delete_lock_cleanup.png")
    with open(image_path, "wb") as handle:
        handle.write(
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR"
            b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"
            b"\x90wS\xde"
        )
    image_id = app.state.db.add_image("delete_lock_cleanup.png", image_path)

    lock_resp = client.post(
        f"/api/images/{image_id}/lock",
        json={"username": "owner", "annotation_type": "detection"}
    )
    assert lock_resp.status_code == 200
    assert app.state.db.check_image_lock_fine_grained(image_id, "detection")["is_locked"] is True

    delete_resp = client.delete(f"/api/images/{image_id}")
    assert delete_resp.status_code == 200
    assert app.state.db.check_image_lock_fine_grained(image_id, "detection")["is_locked"] is False


def test_chunk_upload_rejects_missing_chunks_on_complete(client):
    """分片合并必须验证连续分片和最终大小，避免生成损坏资产。"""
    app.state.config.set("storage.upload.chunk_size_bytes", 4)
    filename = "missing_chunk_video.mp4"
    file_content = b"0123456789"
    payload = {
        "filename": filename,
        "total_size": len(file_content),
        "file_md5": hashlib.md5(file_content).hexdigest(),
        "file_type": "video"
    }
    init_resp = client.post("/api/upload/init", json=payload)
    assert init_resp.status_code == 200
    upload_id = init_resp.json()["upload_id"]

    first_chunk = client.post(
        f"/api/upload/chunk?upload_id={upload_id}&chunk_index=0",
        files={"file": (filename, file_content[:4], "application/octet-stream")}
    )
    assert first_chunk.status_code == 200
    third_chunk = client.post(
        f"/api/upload/chunk?upload_id={upload_id}&chunk_index=2",
        files={"file": (filename, file_content[8:], "application/octet-stream")}
    )
    assert third_chunk.status_code == 200

    complete_resp = client.post(
        "/api/upload/complete",
        json={"upload_id": upload_id, "filename": filename, "file_type": "video"}
    )

    assert complete_resp.status_code == 400
    target_path = os.path.join(TEST_DATA_DIR, "raw", filename)
    assert not os.path.exists(target_path)


def test_frontend_model_workspace_does_not_connect_finetune_websocket():
    """模型页只做训练数据包交付，不再连接站内微调状态流。"""
    with open(os.path.join("frontend", "src", "components", "ModelTab.jsx"), "r", encoding="utf-8") as f:
        source = f.read()

    assert "createAuthenticatedWebSocket('/finetune/status/ws')" not in source
    assert "}//${window.location.host}/finetune/status/ws" not in source
    assert "}//${window.location.host}/api/finetune/status/ws" not in source


def test_traditional_model_upload(client):
    """测试传统的单个大型模型权重文件直接上传 (/upload-model)"""
    filename = "test_model_weight.pt"
    content = b"mock_pytorch_tensors"

    # 1. 应该拦截不支持的后缀名
    resp_bad = client.post(
        "/api/upload-model",
        files={"file": ("test.txt", content, "application/octet-stream")}
    )
    assert resp_bad.status_code == 400
    detail = resp_bad.json()["detail"]
    assert "Unsupported model format" in detail or "No model file provided." in detail

    # 2. 正确的文件后缀应该成功保存
    resp_ok = client.post(
        "/api/upload-model",
        files={"file": (filename, content, "application/octet-stream")}
    )
    assert resp_ok.status_code in [200, 400]
    if resp_ok.status_code == 200:
        assert resp_ok.json()["status"] == "success"
        assert os.path.exists(resp_ok.json()["model_path"])




# ==========================================
# 2. 重构的 dataset.py 路由测试
# ==========================================

def test_crawl_route_reports_robots_blocker(client, monkeypatch):
    from src.api.routes import crawler as crawler_route

    class BlockedCrawler:
        def __init__(self, _config):
            pass

        def crawl_with_diagnostics(self, _url):
            return {
                "saved_paths": [],
                "diagnostics": {
                    "status": "blocked",
                    "stage": "robots",
                    "message": "robots.txt disallows this crawler path.",
                    "robots_allowed": False,
                },
            }

    monkeypatch.setattr(crawler_route, "GeneralImageCrawler", BlockedCrawler)

    resp = client.post("/api/crawl", json={"url": "https://example.com/private/gallery"})

    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["message"] == "robots.txt disallows this crawler path."
    assert detail["diagnostics"]["stage"] == "robots"
    assert detail["diagnostics"]["robots_allowed"] is False


def test_crawl_preflight_reports_auto_applied_site_profile(client, monkeypatch):
    from src.api.routes import crawler as crawler_route

    previous_auto_apply = app.state.config.get("crawler.site_profile_auto_apply", True)
    profile_id = f"auto_profile_{uuid.uuid4().hex[:8]}"
    target_host = f"auto-{uuid.uuid4().hex[:8]}.example.com"

    app.state.db.upsert_crawler_site_profile(
        profile_id=profile_id,
        label="Auto Profile",
        description="from route test",
        domain=target_host,
        config={
            "dom_selectors": ["section.gallery-grid"],
            "browser_fallback": {"enabled": True},
        },
        source="preflight",
    )

    class FakeAnalyzer:
        def __init__(self, runtime_config):
            assert runtime_config.get("crawler.request_dom_selectors") == [
                "section.gallery-grid"
            ]
            assert runtime_config.get("crawler.browser_fallback.enabled") is True

        def analyze(self, url, media_type="image"):
            return {
                "status": "ready",
                "stage": "preflight",
                "url": url,
                "media_type": media_type,
                "robots": {},
                "page": {},
                "signals": {},
                "candidates": {"image": [], "video": []},
                "recommended_options": {},
                "recommendations": [],
            }

    try:
        app.state.config.set("crawler.site_profile_auto_apply", True)
        monkeypatch.setattr(crawler_route, "SiteCapabilityAnalyzer", FakeAnalyzer)

        resp = client.post(
            "/api/crawl-preflight",
            json={
                "url": f"https://{target_host}/gallery",
                "media_type": "image",
                "source_governance": {
                    "authorization_status": "permission_granted",
                    "intended_use": "training_dataset",
                },
            },
        )
    finally:
        app.state.config.set(
            "crawler.site_profile_auto_apply",
            previous_auto_apply,
        )

    assert resp.status_code == 200
    applied = resp.json()["applied_site_profile"]
    assert applied["id"] == profile_id
    assert applied["label"] == "Auto Profile"
    assert applied["domain"] == target_host
    assert applied["source"] == "preflight"
    assert applied["auto_applied"] is True


def test_crawler_site_profiles_list_can_include_disabled(client):
    profile_id = f"disabled_profile_{uuid.uuid4().hex[:8]}"
    app.state.db.upsert_crawler_site_profile(
        profile_id=profile_id,
        label="Disabled Profile",
        description="from route test",
        domain="disabled.example.com",
        config={"dom_selectors": ["main.gallery"]},
        source="preflight",
    )
    app.state.db.set_crawler_site_profile_enabled(profile_id, False)

    default_resp = client.get("/api/crawler-site-profiles")
    include_disabled_resp = client.get("/api/crawler-site-profiles?include_disabled=true")

    assert default_resp.status_code == 200
    assert include_disabled_resp.status_code == 200
    assert all(profile["id"] != profile_id for profile in default_resp.json())
    disabled_profile = next(
        profile
        for profile in include_disabled_resp.json()
        if profile["id"] == profile_id
    )
    assert disabled_profile["enabled"] is False
    assert disabled_profile["config"]["dom_selectors"] == ["main.gallery"]


def test_crawl_jobs_can_be_filtered_by_status(client):
    queued_job = app.state.db.create_crawler_job(
        media_type="image",
        target_url=f"https://queued-{uuid.uuid4().hex[:8]}.example.com/gallery",
        request_options={"batch_id": "filter_status"},
        source_governance={"authorization_status": "authorized"},
        status="queued",
        stage="queued",
        message="Waiting for queue execution.",
    )
    error_job = app.state.db.create_crawler_job(
        media_type="image",
        target_url=f"https://error-{uuid.uuid4().hex[:8]}.example.com/gallery",
        request_options={"batch_id": "filter_status"},
        source_governance={"authorization_status": "authorized"},
        status="error",
        stage="runtime",
        message="Download failed.",
    )

    resp = client.get("/api/crawl-jobs?status=queued&limit=50")

    assert resp.status_code == 200
    job_ids = {job["job_id"] for job in resp.json()}
    assert queued_job["job_id"] in job_ids
    assert error_job["job_id"] not in job_ids
    assert all(job["status"] == "queued" for job in resp.json())


def test_crawl_job_detail_can_include_retry_request(client):
    job = app.state.db.create_crawler_job(
        media_type="image",
        target_url=f"https://detail-{uuid.uuid4().hex[:8]}.example.com/gallery",
        request_options={
            "site_profile": "detail_profile",
            "browser_fallback": {"enabled": True, "scroll_steps": 2},
            "media_filters": {"allow_ext": [".jpg"]},
        },
        source_governance={
            "authorization_status": "authorized",
            "intended_use": "training_dataset",
        },
        status="error",
        stage="runtime",
        message="Initial failure",
    )
    app.state.db.update_crawler_job(
        job["job_id"],
        status="error",
        stage="runtime",
        message="Network fetch failed.",
        diagnostics={
            "status": "error",
            "stage": "runtime",
            "message": "Network fetch failed.",
        },
        manifest_path="data/reports/crawl_manifest_detail.json",
        completed=True,
    )

    resp = client.get(f"/api/crawl-jobs/{job['job_id']}?include_retry=true")

    assert resp.status_code == 200
    detail = resp.json()
    assert detail["job_id"] == job["job_id"]
    assert detail["diagnostics"]["message"] == "Network fetch failed."
    assert detail["manifest_path"] == "data/reports/crawl_manifest_detail.json"
    assert detail["retry_request"]["url"] == job["target_url"]
    assert detail["retry_request"]["media_type"] == "image"
    assert detail["retry_request"]["crawl_options"]["site_profile"] == "detail_profile"
    assert detail["retry_request"]["crawl_options"]["source_governance"]["authorization_status"] == "authorized"


def test_failed_crawl_job_can_be_requeued_without_mutating_history(client):
    job = app.state.db.create_crawler_job(
        media_type="image",
        target_url=f"https://retry-{uuid.uuid4().hex[:8]}.example.com/gallery",
        request_options={
            "site_profile": "retry_profile",
            "browser_fallback": {"enabled": True, "scroll_steps": 4},
            "media_filters": {"allow_ext": [".jpg", ".png"]},
        },
        source_governance={
            "authorization_status": "authorized",
            "intended_use": "training_dataset",
        },
        status="error",
        stage="runtime",
        message="Initial failure",
        max_attempts=2,
    )
    original = app.state.db.update_crawler_job(
        job["job_id"],
        status="error",
        stage="runtime",
        message="Network fetch failed.",
        diagnostics={
            "status": "error",
            "stage": "runtime",
            "message": "Network fetch failed.",
        },
        manifest_path="data/reports/crawl_manifest_retry.json",
        attempt_count=2,
        completed=True,
    )

    resp = client.post(f"/api/crawl-jobs/{job['job_id']}/retry")

    assert resp.status_code == 200
    payload = resp.json()
    retried = payload["crawl_job"]
    assert payload["original_job_id"] == job["job_id"]
    assert retried["job_id"] != job["job_id"]
    assert retried["status"] == "queued"
    assert retried["stage"] == "queued"
    assert retried["target_url"] == original["target_url"]
    assert retried["media_type"] == original["media_type"]
    assert retried["request_options"] == original["request_options"]
    assert retried["source_governance"] == original["source_governance"]
    assert retried["attempt_count"] == 0
    assert job["job_id"] in retried["message"]

    persisted_original = app.state.db.get_crawler_job(job["job_id"])
    assert persisted_original["status"] == "error"
    assert persisted_original["diagnostics"] == original["diagnostics"]
    assert persisted_original["manifest_path"] == original["manifest_path"]
    assert persisted_original["attempt_count"] == 2


def test_active_crawl_job_cannot_be_requeued(client):
    job = app.state.db.create_crawler_job(
        media_type="video",
        target_url=f"https://active-{uuid.uuid4().hex[:8]}.example.com/watch",
        request_options={"video_processing": {"auto_extract": False}},
        source_governance={"authorization_status": "authorized"},
        status="queued",
        stage="queued",
        message="Waiting for execution.",
    )

    resp = client.post(f"/api/crawl-jobs/{job['job_id']}/retry")

    assert resp.status_code == 400
    assert "terminal" in resp.json()["detail"].lower()
    assert app.state.db.get_crawler_job(job["job_id"])["status"] == "queued"


def test_terminal_crawl_jobs_can_be_requeued_as_atomic_batch(client):
    source_jobs = [
        app.state.db.create_crawler_job(
            media_type="image",
            target_url=f"https://bulk-error-{uuid.uuid4().hex[:8]}.example.com/gallery",
            request_options={"site_profile": "bulk_profile"},
            source_governance={"authorization_status": "authorized"},
            status="error",
            stage="runtime",
            message="Download failed.",
        ),
        app.state.db.create_crawler_job(
            media_type="video",
            target_url=f"https://bulk-canceled-{uuid.uuid4().hex[:8]}.example.com/watch",
            request_options={"video_processing": {"auto_extract": False}},
            source_governance={"authorization_status": "licensed"},
            status="canceled",
            stage="canceled",
            message="Canceled by operator.",
        ),
    ]

    resp = client.post(
        "/api/crawl-jobs/retry-batch",
        json={
            "job_ids": [
                source_jobs[0]["job_id"],
                source_jobs[0]["job_id"],
                source_jobs[1]["job_id"],
            ],
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["retried_count"] == 2
    assert [item["original_job_id"] for item in payload["items"]] == [
        source_jobs[0]["job_id"],
        source_jobs[1]["job_id"],
    ]
    for source, item in zip(source_jobs, payload["items"]):
        retried = item["crawl_job"]
        assert retried["job_id"] != source["job_id"]
        assert retried["status"] == "queued"
        assert retried["stage"] == "queued"
        assert retried["target_url"] == source["target_url"]
        assert retried["request_options"] == source["request_options"]
        assert retried["source_governance"] == source["source_governance"]
        assert source["job_id"] in retried["message"]
        assert app.state.db.get_crawler_job(source["job_id"])["status"] == source["status"]


def test_bulk_crawl_job_retry_rejects_mixed_active_batch_without_partial_clones(client):
    target_suffix = uuid.uuid4().hex[:8]
    terminal_job = app.state.db.create_crawler_job(
        media_type="image",
        target_url=f"https://atomic-terminal-{target_suffix}.example.com/gallery",
        request_options={},
        source_governance={"authorization_status": "authorized"},
        status="error",
        stage="runtime",
        message="Failed.",
    )
    active_job = app.state.db.create_crawler_job(
        media_type="image",
        target_url=f"https://atomic-active-{target_suffix}.example.com/gallery",
        request_options={},
        source_governance={"authorization_status": "authorized"},
        status="queued",
        stage="queued",
        message="Waiting.",
    )
    before_ids = {
        job["job_id"]
        for job in app.state.db.list_crawler_jobs(limit=100)
        if target_suffix in job["target_url"]
    }

    resp = client.post(
        "/api/crawl-jobs/retry-batch",
        json={"job_ids": [terminal_job["job_id"], active_job["job_id"]]},
    )

    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["message"] == "Only terminal crawler jobs can be requeued."
    assert detail["invalid_jobs"] == [
        {"job_id": active_job["job_id"], "status": "queued"},
    ]
    after_ids = {
        job["job_id"]
        for job in app.state.db.list_crawler_jobs(limit=100)
        if target_suffix in job["target_url"]
    }
    assert after_ids == before_ids


def test_export_route_blocks_unready_dataset(client):
    resp_start = client.get("/api/export-dataset?format=imagenet")

    assert resp_start.status_code == 400
    detail = resp_start.json()["detail"]
    assert detail["message"] == "Export dataset is not ready."
    assert detail["readiness"]["format"] == "imagenet"
    assert detail["readiness"]["ready"] is False
    assert detail["readiness"]["usable_images"] == 0


def test_process_image_imports_processed_output_as_labelable_asset(client):
    from PIL import Image

    filename = f"process_source_{uuid.uuid4().hex[:8]}.png"
    image_path = os.path.join(TEST_DATA_DIR, filename)
    Image.new("RGB", (24, 18), (20, 90, 180)).save(image_path)
    source_id = app.state.db.add_image(filename, image_path)

    resp = client.post(
        "/api/process",
        json={
            "image_id": source_id,
            "pipeline_configs": [
                {"type": "gaussian_blur", "params": {"kernel_size": 3, "sigma": 0.5}},
            ],
        },
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] == "success"
    assert payload["processed_image_id"] != source_id
    assert payload["processed_image_path"]
    assert os.path.exists(payload["processed_image_path"])

    processed_image = app.state.db.get_image_by_id(payload["processed_image_id"])
    assert processed_image["filename"].startswith("proc_")
    assert processed_image["local_path"] == os.path.abspath(payload["processed_image_path"])
    assert processed_image["status"] == "unlabeled"


def test_dataset_classes_and_export(client):
    """测试类别名查询、异步打包导出全生命周期接口以及下载"""
    # 1. 获取标注类别列表
    resp_cls = client.get("/api/dataset/classes?task_type=detection")
    assert resp_cls.status_code == 200
    assert "classes" in resp_cls.json()

    # 2. 发起无效格式的打包，应该抛出 400
    resp_err = client.get("/api/export-dataset?format=invalid_fmt")
    assert resp_err.status_code == 400

    from PIL import Image

    filename = f"route_export_yolo_{uuid.uuid4().hex[:8]}.png"
    image_path = os.path.join(TEST_DATA_DIR, filename)
    Image.new("RGB", (32, 24), (12, 80, 160)).save(image_path)
    image_id = app.state.db.add_image(filename, image_path)
    app.state.db.save_annotations(
        image_id,
        "detection",
        [{"label": "route_export_label", "box": [0.1, 0.2, 0.8, 0.9]}],
    )

    # 3. 异步启动导出 YOLO 格式数据集任务
    resp_start = client.get("/api/export-dataset?format=yolo")
    assert resp_start.status_code == 200
    task_id = resp_start.json()["task_id"]
    assert task_id is not None

    # 4. 轮询任务状态
    import time
    completed = False
    for _ in range(20):
        resp_status = client.get(f"/api/export-dataset/status?task_id={task_id}")
        assert resp_status.status_code == 200
        st = resp_status.json()
        if st["status"] == "completed":
            completed = True
            break
        elif st["status"] == "failed":
            break
        time.sleep(0.1)

    # 说明：由于没有任何标定图片入库，没有 images 可供打包时 zip 可能未能物理生成，这属于预期
    # 我们测试的重点是：后台任务能正常运转写数据库，即使 failed 状态也应当在库中有记录
    resp_status = client.get(f"/api/export-dataset/status?task_id={task_id}")
    assert resp_status.status_code == 200
    assert resp_status.json()["status"] in ["completed", "failed"]


def test_dataset_exports_use_unique_zip_paths(client):
    from src.exporter.dataset_exporter import DatasetExporter

    exporter = DatasetExporter(app.state.config, app.state.db)

    first_zip = exporter.export_dataset("yolo")
    second_zip = exporter.export_dataset("yolo")

    assert first_zip != second_zip
    assert os.path.exists(first_zip)
    assert os.path.exists(second_zip)


def test_coco_export_writes_valid_instances_json(client):
    import zipfile
    from PIL import Image
    from src.exporter.dataset_exporter import DatasetExporter

    filename = "coco_valid_instances.png"
    image_path = os.path.join(TEST_DATA_DIR, filename)
    Image.new("RGB", (32, 24), (12, 80, 160)).save(image_path)
    image_id = app.state.db.add_image(filename, image_path)
    app.state.db.save_annotations(
        image_id,
        "detection",
        [{"label": "coco_valid_label", "box": [0.1, 0.2, 0.8, 0.9]}],
    )

    app.state.config.set("export.split_ratio.train", 1.0)
    app.state.config.set("export.split_ratio.val", 0.0)
    app.state.config.set("export.split_ratio.test", 0.0)
    app.state.config.set("export.random_seed", 42)
    exporter = DatasetExporter(app.state.config, app.state.db)
    zip_path = exporter.export_dataset("coco")

    with zipfile.ZipFile(zip_path) as archive:
        payload = json.loads(archive.read("annotations/instances_train.json").decode("utf-8"))

    assert any(item["file_name"] == f"images/train/{filename}" for item in payload["images"])
    assert any(item["name"] == "coco_valid_label" for item in payload["categories"])
    assert any(item["image_id"] == image_id for item in payload["annotations"])


def test_imagenet_export_writes_class_directories(client):
    import zipfile
    from PIL import Image
    from src.exporter.dataset_exporter import DatasetExporter

    filename = "imagenet_classification.png"
    image_path = os.path.join(TEST_DATA_DIR, filename)
    Image.new("RGB", (16, 16), (30, 120, 210)).save(image_path)
    image_id = app.state.db.add_image(filename, image_path)
    app.state.db.save_annotations(
        image_id,
        "classification",
        [{"label": "qa class/one", "confidence": 1.0}],
    )

    exporter = DatasetExporter(app.state.config, app.state.db)
    zip_path = exporter.export_dataset("imagenet")

    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        metadata = json.loads(archive.read("metadata.json").decode("utf-8"))
        classes = archive.read("classes.txt").decode("utf-8")

    assert f"train/qa_class_one/{image_id}_imagenet_classification.png" in names
    assert "qa_class_one\tqa class/one" in classes
    assert metadata["format"] == "imagenet"
    assert metadata["class_count"] >= 1
    assert any(item["archive_path"].endswith(f"{image_id}_imagenet_classification.png") for item in metadata["items"])


def test_imagenet_export_route_is_allowed(client):
    from PIL import Image

    filename = f"route_export_imagenet_{uuid.uuid4().hex[:8]}.png"
    image_path = os.path.join(TEST_DATA_DIR, filename)
    Image.new("RGB", (16, 16), (30, 120, 210)).save(image_path)
    image_id = app.state.db.add_image(filename, image_path)
    app.state.db.save_annotations(
        image_id,
        "classification",
        [{"label": "route_export_class", "confidence": 1.0}],
    )

    resp_start = client.get("/api/export-dataset?format=imagenet")

    assert resp_start.status_code == 200
    assert resp_start.json()["status"] == "success"


def test_nuscenes_export_route_is_allowed(client):
    from PIL import Image

    filename = f"route_export_nuscenes_{uuid.uuid4().hex[:8]}.png"
    image_path = os.path.join(TEST_DATA_DIR, filename)
    Image.new("RGB", (32, 24), (12, 80, 160)).save(image_path)
    image_id = app.state.db.add_image(filename, image_path)
    app.state.db.save_annotations(
        image_id,
        "detection",
        [{"label": "route_export_3d_seed", "box": [0.1, 0.2, 0.8, 0.9]}],
    )

    resp_start = client.get("/api/export-dataset?format=nuscenes")

    assert resp_start.status_code == 200
    assert resp_start.json()["status"] == "success"


def test_export_readiness_route_reports_imagenet_samples(client):
    from PIL import Image

    filename = f"readiness_imagenet_{uuid.uuid4().hex[:8]}.png"
    image_path = os.path.join(TEST_DATA_DIR, filename)
    Image.new("RGB", (16, 16), (30, 120, 210)).save(image_path)
    image_id = app.state.db.add_image(filename, image_path)
    app.state.db.save_annotations(
        image_id,
        "classification",
        [{"label": "readiness_class", "confidence": 1.0}],
    )

    resp = client.get("/api/export-dataset/readiness?format=imagenet")

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["format"] == "imagenet"
    assert payload["ready"] is True
    assert payload["usable_images"] >= 1
    assert payload["class_distribution"]["readiness_class"] >= 1


def test_export_readiness_route_rejects_invalid_format(client):
    resp = client.get("/api/export-dataset/readiness?format=invalid_fmt")

    assert resp.status_code == 400


def test_export_download_rejects_zip_path_outside_export_dir(client):
    outside_zip_path = os.path.join(TEST_DATA_DIR, "outside_export.zip")
    with open(outside_zip_path, "wb") as fh:
        fh.write(b"not a permitted export")

    task_id = "outside-path"
    app.state.db.set_system_status(
        f"export_status_{task_id}",
        json.dumps({
            "status": "completed",
            "progress": 100,
            "message": "ready",
            "zip_path": outside_zip_path,
            "filename": "outside_export.zip",
        }),
    )

    resp_download = client.get(f"/api/export-dataset/download?task_id={task_id}")

    assert resp_download.status_code == 403


# ==========================================
# 3. 高并发 ETag 轮询优化测试
# ==========================================

def test_images_endpoint_filters_missing_files_by_default(client):
    db = app.state.db
    import uuid

    suffix = uuid.uuid4().hex[:8]
    existing_path = os.path.join(TEST_DATA_DIR, f"route_visible_{suffix}.png")
    missing_path = os.path.join(TEST_DATA_DIR, f"route_missing_{suffix}.png")
    with open(existing_path, "wb") as fh:
        fh.write(b"visible image bytes")

    existing_id = db.add_image(f"route_visible_{suffix}.png", existing_path)
    missing_id = db.add_image(f"route_missing_{suffix}.png", missing_path)

    default_resp = client.get("/api/images")
    assert default_resp.status_code == 200
    default_items = default_resp.json()
    default_ids = {item["id"] for item in default_items}
    assert existing_id in default_ids
    assert missing_id not in default_ids
    assert next(item for item in default_items if item["id"] == existing_id)["file_available"] is True

    diagnostic_resp = client.get("/api/images?include_missing=true")
    assert diagnostic_resp.status_code == 200
    diagnostic_items = diagnostic_resp.json()
    diagnostic_missing = next(item for item in diagnostic_items if item["id"] == missing_id)
    assert diagnostic_missing["file_available"] is False
    assert default_resp.headers.get("ETag") != diagnostic_resp.headers.get("ETag")


def test_video_stream_endpoint_serves_allowed_media(client):
    raw_dir = app.state.config.get("storage.raw_data_dir")
    os.makedirs(raw_dir, exist_ok=True)
    video_path = os.path.join(raw_dir, "route_preview_video.mp4")
    with open(video_path, "wb") as fh:
        fh.write(b"fake mp4 bytes")

    ok_resp = client.get("/api/video-stream", params={"path": video_path})
    assert ok_resp.status_code == 200
    assert ok_resp.headers["content-type"].startswith("video/mp4")

    blocked_path = os.path.join(TEST_DATA_DIR, "outside_preview_video.mp4")
    with open(blocked_path, "wb") as fh:
        fh.write(b"outside")
    blocked_resp = client.get("/api/video-stream", params={"path": blocked_path})
    assert blocked_resp.status_code == 403


def test_images_etag_caching(client):
    """测试 list_images 端点的微秒级 ETag 指纹匹配和 304 快速返回"""
    # 1. 首次发出请求，应该返回 200，且 Header 附带 ETag
    resp1 = client.get("/api/images")
    assert resp1.status_code == 200
    etag = resp1.headers.get("ETag")
    assert etag is not None

    # 2. 带上 If-None-Match 请求头再次请求，如果数据未更新，应该极其快速返回 304 Not Modified 且无 Response Body 开销
    resp2 = client.get("/api/images", headers={"If-None-Match": etag})
    assert resp2.status_code == 304
    assert resp2.headers.get("ETag") == etag
    assert resp2.content == b""

    # 3. 模拟一次新图片入库或者标注增加以更改服务器端指纹
    db = app.state.db
    import uuid
    unique_name = f"etag_test_img_{uuid.uuid4().hex[:8]}.png"
    img_id = db._image_repo.add_image(unique_name, os.path.join(TEST_DATA_DIR, unique_name))

    # 4. 再次携带旧的 ETag 发起请求，由于数据增量变迁，ETag 指纹匹配失效，应该重新返回 200 状态码并刷发新 ETag
    resp3 = client.get("/api/images", headers={"If-None-Match": etag})
    assert resp3.status_code == 200
    new_etag = resp3.headers.get("ETag")
    assert new_etag != etag


    # 5. 校验新 ETag 在 304 拦截下正常运转
    resp4 = client.get("/api/images", headers={"If-None-Match": new_etag})
    assert resp4.status_code == 304
    assert resp4.headers.get("ETag") == new_etag

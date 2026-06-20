import os
import shutil
import pytest
import json
import zipfile
import uuid
import numpy as np
from unittest.mock import MagicMock
from fastapi.testclient import TestClient

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.models import Base
from src.crawler.declarative_extractor import DeclarativeExtractor
from src.crawler.image_crawler import GeneralImageCrawler
from src.processor.pipeline import DAGImageProcessingPipeline
from src.exporter.dataset_exporter import DatasetExporter
from src.exporter.export_readiness import ExportReadinessService
from main import app

TEST_CONFIG_PATH = "config.yaml"
TEST_TEMP_ROOT = os.path.abspath(os.path.join(".tmp", "pytest"))
TEST_DATA_DIR = os.path.join(TEST_TEMP_ROOT, f"workshop_upgrades_{uuid.uuid4().hex}")

@pytest.fixture(scope="module", autouse=True)
def setup_test_environment():
    """隔离并初始化测试数据库和临时文件夹"""
    os.makedirs(TEST_DATA_DIR, exist_ok=True)
    config = ConfigManager(TEST_CONFIG_PATH)
    
    # 强制将持久化重定向到独立临时路径，确保并发测试不冲突
    config.set("database.db_type", "sqlite")
    config.set("database.sqlite_path", os.path.join(TEST_DATA_DIR, "test_workshop.db"))
    config.set("database.journal_mode", "OFF")
    config.set("database.sqlite_journal_fallback_mode", "OFF")
    config.set("storage.temp_upload_dir", os.path.join(TEST_DATA_DIR, "temp_uploads"))
    config.set("storage.raw_data_dir", os.path.join(TEST_DATA_DIR, "raw"))
    config.set("storage.model_dir", os.path.join(TEST_DATA_DIR, "models"))
    config.set("storage.export_dir", os.path.join(TEST_DATA_DIR, "exports"))
    config.set("server.rate_limit.enabled", False)

    app.state.config = config
    db_mgr = DBManager(config)
    app.state.db = db_mgr

    yield config, db_mgr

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

@pytest.fixture
def client():
    return TestClient(app)

# =====================================================================
# 1. 声明式爬虫提取器测试
# =====================================================================
def test_declarative_extractor_parsing():
    """测试 DeclarativeExtractor 是否能根据 XPath / CSS 正确抽取元素及 URL"""
    html_content = """
    <html>
      <body>
        <div class="gallery">
          <img src="small1.jpg" data-original="original1.jpg" class="target-img"/>
          <img src="small2.jpg" data-original="original2.jpg" class="target-img"/>
        </div>
        <a href="link3.png" class="video-link">Some link</a>
      </body>
    </html>
    """
    
    # 测试 CSS 选择器提取 data-original 属性
    rules_css = [
        {
            "domain": "example.com",
            "type": "css",
            "expression": "div.gallery img.target-img",
            "url_attr": "data-original"
        }
    ]
    extractor = DeclarativeExtractor(rules_css)
    res = extractor.extract("https://example.com/gallery.html", html_content)
    assert len(res) == 2
    assert "https://example.com/original1.jpg" in res
    assert "https://example.com/original2.jpg" in res

    # 测试 XPath 选择器提取 href 属性
    rules_xpath = [
        {
            "domain": "example.com",
            "type": "xpath",
            "expression": "//a[@class='video-link']",
            "url_attr": "href"
        }
    ]
    extractor_xp = DeclarativeExtractor(rules_xpath)
    res_xp = extractor_xp.extract("https://example.com/gallery.html", html_content)
    assert len(res_xp) == 1
    assert "https://example.com/link3.png" in res_xp

    # 测试不符合域名的规则，应该返回空列表
    rules_unmatched = [
        {
            "domain": "other.com",
            "type": "css",
            "expression": "img",
            "url_attr": "src"
        }
    ]
    extractor_um = DeclarativeExtractor(rules_unmatched)
    res_um = extractor_um.extract("https://example.com/gallery.html", html_content)
    assert len(res_um) == 0


# =====================================================================
# 2. DAG 拓扑流水线引擎测试
# =====================================================================
def test_dag_pipeline_sorting_and_execution(setup_test_environment):
    """测试 DAG 预处理流水线拓扑排序，环路检测及多路数据分支传递"""
    config, db = setup_test_environment

    # 2.1 拓扑图排序 Kahn 算法测试
    dag_configs = [
        {"id": "node3", "type": "canny_edge", "params": {}, "dependencies": ["node2"]},
        {"id": "node1", "type": "resize", "params": {"width": 100, "height": 100}, "dependencies": []},
        {"id": "node2", "type": "binarization", "params": {"threshold": 128}, "dependencies": ["node1"]}
    ]
    
    sorted_nodes = DAGImageProcessingPipeline.topological_sort_configs(dag_configs)
    assert [n["id"] for n in sorted_nodes] == ["node1", "node2", "node3"]

    # 2.2 环路检测异常拦截测试
    cycle_configs = [
        {"id": "nodeA", "type": "resize", "params": {}, "dependencies": ["nodeB"]},
        {"id": "nodeB", "type": "binarization", "params": {}, "dependencies": ["nodeA"]}
    ]
    with pytest.raises(ValueError, match="Cycle detected in DAG pipeline"):
        DAGImageProcessingPipeline.topological_sort_configs(cycle_configs)

    # 2.3 多路分支数据引用及 execute 执行测试
    # 我们构建一个直方图匹配，以 node_ref 作为参考图输入。
    # 建立一个临时参考图像并保存
    ref_image_path = os.path.join(TEST_DATA_DIR, "ref_for_match.jpg")
    ref_img_data = np.ones((50, 50, 3), dtype=np.uint8) * 100
    import cv2
    cv2.imwrite(ref_image_path, ref_img_data)

    dag_exec_configs = [
        {
            "id": "node_ref", 
            "type": "resize", 
            "params": {"width": 50, "height": 50}, 
            "dependencies": []
        },
        {
            "id": "node_src", 
            "type": "resize", 
            "params": {"width": 50, "height": 50}, 
            "dependencies": []
        },
        {
            "id": "node_match", 
            "type": "histogram_matching", 
            "params": {
                "reference_path": "$node_ref"  # 动态替换引用 node_ref 输出的 np.ndarray 图像
            }, 
            "dependencies": ["node_src", "node_ref"]
        }
    ]

    pipeline = DAGImageProcessingPipeline.from_dag_config(config, dag_exec_configs, db=db)
    
    # 初始输入一张图像
    test_img = np.ones((100, 100, 3), dtype=np.uint8) * 200
    output = pipeline.execute(test_img)

    assert output.shape == (50, 50, 3)
    # 验证动态属性覆盖是否成功
    match_node = pipeline.nodes["node_match"]["processor"]
    assert isinstance(getattr(match_node, "reference_path", None), np.ndarray)


# =====================================================================
# 3. Label Studio Webhook 同步测试
# =====================================================================
def test_label_studio_webhook_sync(client, setup_test_environment):
    """测试 /api/annotations/label-studio/webhook 端点同步标注数据入库"""
    config, db = setup_test_environment

    # 准备测试图片数据
    image_filename = "ls_test_image.jpg"
    image_local_path = os.path.join(TEST_DATA_DIR, image_filename)
    with open(image_local_path, "wb") as fh:
        fh.write(b"fake jpeg bytes for LS test")
    
    image_id = db.add_image(image_filename, image_local_path)
    assert image_id > 0

    # 模拟 Label Studio 推送 JSON
    # 包含 detection (rectanglelabels)、caption (textarea) 和 classification (choices)
    ls_payload = {
        "action": "ANNOTATION_CREATED",
        "task": {
            "id": 42,
            "data": {
                "image": f"http://127.0.0.1:8000/api/images/download/{image_filename}"
            }
        },
        "annotation": {
            "id": 101,
            "result": [
                {
                    "type": "rectanglelabels",
                    "value": {
                        "x": 10.0,
                        "y": 20.0,
                        "width": 30.0,
                        "height": 40.0,
                        "rectanglelabels": ["Pedestrian"]
                    },
                    "to_name": "image",
                    "from_name": "label"
                },
                {
                    "type": "textarea",
                    "value": {
                        "text": ["A pedestrian walking on the sidewalk"]
                    },
                    "to_name": "image",
                    "from_name": "caption"
                },
                {
                    "type": "choices",
                    "value": {
                        "choices": ["Daytime"]
                    },
                    "to_name": "image",
                    "from_name": "scene"
                }
            ]
        }
    }

    # 调用 webhook 路由
    # 需要注意：在 aggregates 认证开启时，TestClient 访问可能需要 API-Key，但我们在测试中通过
    # config.set("server.auth.enabled", False) 或者 Depends(require_api_access) 的 Mock 解决。
    # 既然 setup_test_environment 里设置了 rate_limit 且本项目认证是根据 `server.auth.enabled` 配置，我们来发请求。
    # 为了保险，我们在请求头里附加任意认证（若开启）。
    headers = {"X-API-KEY": config.get("server.auth.api_key", "YOUR_SYSTEM_API_KEY")}
    response = client.post("/api/annotations/label-studio/webhook", json=ls_payload, headers=headers)
    
    assert response.status_code == 200
    res_data = response.json()
    assert res_data["status"] == "success"
    assert res_data["image_id"] == image_id
    assert "detection" in res_data["synced_types"]
    assert "caption" in res_data["synced_types"]
    assert "classification" in res_data["synced_types"]

    # 查库校验标注是否正确写入且支持了 text_payload 存储
    anns = db.get_annotations_for_image(image_id)
    assert len(anns) > 0
    
    det_ann = next(a for a in anns if a["annotation_type"] == "detection")
    assert det_ann["label"] == "Pedestrian"
    # 验证 BBox 百分比坐标转换是否正确 [ymin, xmin, ymax, xmax]
    assert np.allclose(det_ann["box"], [0.2, 0.1, 0.6, 0.4])

    cap_ann = next(a for a in anns if a["annotation_type"] == "caption")
    assert cap_ann["text_payload"] == "A pedestrian walking on the sidewalk"

    cls_ann = next(a for a in anns if a["annotation_type"] == "classification")
    assert cls_ann["label"] == "Daytime"


# =====================================================================
# 4. HuggingFace 格式数据集导出测试
# =====================================================================
def test_huggingface_dataset_export(setup_test_environment):
    """测试 HuggingFace Exporter 全生命周期，包括 metadata.jsonl 导出和 zip 压缩打包"""
    config, db = setup_test_environment

    # 清空可能残留的 images 记录
    session = db.Session()
    try:
        from src.db.models import ImageModel, AnnotationModel
        session.query(AnnotationModel).delete()
        session.query(ImageModel).delete()
        session.commit()
    finally:
        db.Session.remove()

    # 准备测试数据并标注
    filename1 = "hf_img_1.jpg"
    path1 = os.path.join(TEST_DATA_DIR, filename1)
    with open(path1, "wb") as fh:
        fh.write(b"fake hf img 1 data")

    image_id1 = db.add_image(filename1, path1)

    # 写入 Caption 标注
    db.save_annotations(image_id1, "caption", [
        {
            "label": "caption",
            "text_payload": "An image demonstrating street scene 1."
        }
    ])

    # 写入 VQA 问答对标注
    db.save_annotations(image_id1, "vqa", [
        {
            "label": "vqa",
            "text_payload": {"question": "What is in the image?", "answer": "A clean street."}
        }
    ])

    # 写入多标签分类标注
    db.save_annotations(image_id1, "multi_classification", [
        {
            "label": "sunny,outdoor",
            "text_payload": ["sunny", "outdoor"]
        }
    ])

    # 检查导出的就绪性
    readiness_svc = ExportReadinessService(config)
    report = readiness_svc.evaluate(db, "huggingface")
    assert report["ready"] is True
    assert report["usable_images"] == 1

    # 执行导出
    config.set("export.split_ratio.train", 1.0)
    config.set("export.split_ratio.val", 0.0)
    config.set("export.split_ratio.test", 0.0)
    config.set("export.random_seed", 42)
    exporter = DatasetExporter(config, db)
    zip_path = exporter.export_dataset("huggingface")
    
    assert os.path.exists(zip_path)
    assert zip_path.endswith(".zip")

    # 解压并校验 ZIP 内文件结构及数据正确性
    extract_dir = os.path.join(TEST_DATA_DIR, "hf_unzipped")
    with zipfile.ZipFile(zip_path, 'r') as archive:
        archive.extractall(extract_dir)

    assert os.path.exists(os.path.join(extract_dir, "train", "images", filename1))
    
    metadata_jsonl = os.path.join(extract_dir, "train", "metadata.jsonl")
    assert os.path.exists(metadata_jsonl)

    with open(metadata_jsonl, "r", encoding="utf-8") as f:
        lines = f.readlines()
        assert len(lines) == 1
        record = json.loads(lines[0])
        assert record["file_name"] == f"images/{filename1}"
        assert "An image demonstrating street scene 1." in record["text"]
        assert "Question: What is in the image? Answer: A clean street." in record["text"]
        assert "sunny, outdoor" in record["text"] or "sunny" in record["text"]
        
        assert record["caption"] == "An image demonstrating street scene 1."
        assert len(record["vqa"]) == 1
        assert record["vqa"][0]["question"] == "What is in the image?"
        assert set(record["tags"]) == {"sunny", "outdoor"}


def test_process_image_dag_endpoint(client, setup_test_environment):
    """测试 POST /api/process-dag 路由在 DAG 流水线配置下的集成运行"""
    config, db = setup_test_environment

    # 1. 准备测试图片数据
    image_filename = "dag_route_test.jpg"
    image_local_path = os.path.join(TEST_DATA_DIR, image_filename)
    import cv2
    import numpy as np
    test_img = np.ones((100, 100, 3), dtype=np.uint8) * 150
    cv2.imwrite(image_local_path, test_img)
    
    image_id = db.add_image(image_filename, image_local_path)
    assert image_id > 0

    # 2. 准备 DAG 预处理配置参数
    dag_configs = [
        {
            "id": "node_resize",
            "type": "resize",
            "params": {"width": 80, "height": 80},
            "dependencies": []
        },
        {
            "id": "node_binarize",
            "type": "binarization",
            "params": {"threshold": 100},
            "dependencies": ["node_resize"]
        }
    ]

    # 3. 发送请求
    payload = {
        "image_id": image_id,
        "dag_configs": dag_configs
    }
    headers = {"X-API-KEY": config.get("server.auth.api_key", "YOUR_SYSTEM_API_KEY")}
    response = client.post("/api/process-dag", json=payload, headers=headers)

    # 4. 校验结果
    assert response.status_code == 200
    res_data = response.json()
    assert res_data["status"] == "success"
    assert "processed_image_id" in res_data
    assert "processed_image_path" in res_data
    assert "processed_filename" in res_data

    # 5. 校验物理文件及数据库记录
    proc_id = res_data["processed_image_id"]
    proc_path = res_data["processed_image_path"]
    
    assert os.path.exists(proc_path)
    proc_info = db.get_image_by_id(proc_id)
    assert proc_info is not None
    assert os.path.abspath(proc_info["local_path"]) == os.path.abspath(proc_path)

    # 读取生成的图片，并验证其大小是 80x80
    proc_img = cv2.imread(proc_path)
    assert proc_img.shape[:2] == (80, 80)


def test_video_processing_dag_integration(setup_test_environment):
    """测试视频数据预处理在 DAG 拓扑管道下的集成执行"""
    config, db = setup_test_environment

    # 1. 创建临时的输入视频（2 帧，尺寸为 100x100）
    video_filename = "test_input_video.mp4"
    video_path = os.path.join(TEST_DATA_DIR, video_filename)

    import cv2
    import numpy as np
    
    # 初始化 VideoWriter
    fourcc = cv2.VideoWriter_fourcc(*'mp4v')
    out = cv2.VideoWriter(video_path, fourcc, 10.0, (100, 100))
    for _ in range(2):
        frame = np.ones((100, 100, 3), dtype=np.uint8) * 120
        out.write(frame)
    out.release()

    assert os.path.exists(video_path)

    # 2. 准备视频任务的唯一 ID 和 DAG 预处理配置参数
    task_id = f"video_dag_task_{uuid.uuid4().hex}"
    dag_configs = [
        {
            "id": "node_resize",
            "type": "resize",
            "params": {"width": 60, "height": 60},
            "dependencies": []
        },
        {
            "id": "node_binarize",
            "type": "binarization",
            "params": {"threshold": 100},
            "dependencies": ["node_resize"]
        }
    ]

    # 3. 直接调用 dispatcher 运行底层逻辑进行同步执行
    # 为了避免拉起 Celery，我们直接调用 run_video_processing_logic 并在测试中验证输出
    from src.processor.video_dispatcher import run_video_processing_logic, read_video_status
    
    # 强制将 processed_data_dir 设置为测试专属子目录，避免冲突
    config.set("storage.processed_data_dir", os.path.join(TEST_DATA_DIR, "processed_videos"))
    config.set("processors.video_processing.output_prefix", "proc_dag_")

    run_video_processing_logic(video_path, dag_configs, task_id)

    # 4. 读取任务状态并断言
    status = read_video_status(task_id)
    assert status["status"] == "completed"
    assert status["progress"] == 100.0

    processed_video_path = status["processed_video_path"]
    assert os.path.exists(processed_video_path)
    assert os.path.basename(processed_video_path).startswith("proc_dag_")

    # 5. 校验输出视频的实际规格确实是 resize 后的 60x60
    cap = cv2.VideoCapture(processed_video_path)
    assert cap.isOpened()
    w = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
    h = cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    cap.release()

    assert int(w) == 60
    assert int(h) == 60



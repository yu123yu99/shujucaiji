import os
import pytest
from unittest.mock import patch, MagicMock
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from src.config.config_manager import ConfigManager
from src.db.db_migrator import DBMigrationWizard
from src.db.models import Base, ImageModel, AnnotationModel, LidarAnnotationModel, VideoTaskModel, SystemStatusModel, AnnotationLockModel

def test_db_migrator_full_transaction():
    """
    数据迁移工具的完整功能级仿真单测。
    通过使用两个独立的物理隔离 SQLite 内存数据库作为 Source 和 Destination，
    实打实地运行全表 Schema 自动创建、事务级批量数据同步以及行数一致性比对。
    """
    config = ConfigManager()
    original_db_password = config.raw_config.get("database", {}).get("password")
    config.set("database.password", "mock-postgres-password")

    # 1. 物理创建内存源库 Source Engine 并写入测试数据
    src_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(src_engine)

    SrcSession = sessionmaker(bind=src_engine)
    src_session = SrcSession()

    # 写入种子数据
    img1 = ImageModel(
        id=1,
        filename="cam_frame_0.jpg",
        local_path=os.path.abspath("cam_frame_0.jpg"),
        status="unlabeled",
        calibration_params='{"fx": 520.0}',
    )
    img2 = ImageModel(id=2, filename="cam_frame_1.jpg", local_path=os.path.abspath("cam_frame_1.jpg"), status="unlabeled")
    src_session.add_all([img1, img2])
    src_session.flush()

    ann1 = AnnotationModel(id=10, image_id=1, annotation_type="classification", label="car", confidence=0.95)
    l_ann1 = LidarAnnotationModel(id=20, image_id=1, box_pos='{"x":0,"y":0,"z":0}', box_size='{"w":1,"h":2,"d":1}', box_yaw=0.0, label="car")
    task1 = VideoTaskModel(id=30, task_id="task_999", video_path="fake.mp4", status="completed", progress=100)
    status1 = SystemStatusModel(key="test_key", value="test_val")
    lock1 = AnnotationLockModel(id=40, image_id=1, annotation_type="detection", locked_by="user_test")

    src_session.add_all([ann1, l_ann1, task1, status1, lock1])
    src_session.commit()

    # 2. 物理创建内存目的库 Destination Engine
    dst_engine = create_engine("sqlite:///:memory:")
    # 注意：目的端先是完全空白的，没有运行 create_all

    # 3. 构造迁移器
    wizard = DBMigrationWizard(config)

    # 4. Mock 掉 psycopg2 驱动导入、create_engine 以及配置文件写入，使其在内存中强一致运行
    import sys
    # 备份全局 sys.modules 原有状态，阻断全局测试沙盒污染
    orig_psycopg2 = sys.modules.get("psycopg2")
    sys.modules["psycopg2"] = MagicMock()

    try:
        # 拦截 SQLite 和 PG 的 create_engine，分别指向我们的内存源与目的
        def mock_create_engine(url, *args, **kwargs):
            if "postgresql" in url:
                return dst_engine
            return src_engine

        with patch("src.db.db_migrator.create_engine", side_effect=mock_create_engine):
            with patch.object(config, "save_config") as mock_save:

                # 物理触发第一次全量一键迁移
                success = wizard.execute_migration()

                assert success is True
                assert mock_save.called is True

                # 5. 校验目的端内存库是否完好接收了第一批数据
                DstSession = sessionmaker(bind=dst_engine)
                dst_session = DstSession()

                assert dst_session.query(ImageModel).count() == 2
                assert dst_session.query(AnnotationModel).count() == 1
                assert dst_session.query(LidarAnnotationModel).count() == 1
                assert dst_session.query(VideoTaskModel).count() == 1
                assert dst_session.query(SystemStatusModel).count() == 1
                assert dst_session.query(AnnotationLockModel).count() == 1
                dst_session.close()

                # 6. 【增量断点续传测试】在 SQLite 源数据库中追加第三张图片 img3
                img3 = ImageModel(id=3, filename="cam_frame_2.jpg", local_path=os.path.abspath("cam_frame_2.jpg"), status="unlabeled")
                src_session.add(img3)
                src_session.commit()

                # 再次执行迁移，由于有断点续传与 ID 幂等拦截，绝对不应该触发 duplicate key 主键冲突
                success_resume = wizard.execute_migration()
                assert success_resume is True

                # 再次校验目的端，必须包含增量追加的 img3，总图片数应为 3
                dst_session = DstSession()
                assert dst_session.query(ImageModel).count() == 3

                migrated_img3 = dst_session.get(ImageModel, 3)
                assert migrated_img3.filename == "cam_frame_2.jpg"

                # 校验原有映射字段的完好无损性
                migrated_img = dst_session.get(ImageModel, 1)
                assert migrated_img.filename == "cam_frame_0.jpg"
                assert migrated_img.calibration_params == '{"fx": 520.0}'

                migrated_ann = dst_session.get(AnnotationModel, 10)
                assert migrated_ann.label == "car"
                assert migrated_ann.image_id == 1

                dst_session.close()
    finally:
        # 彻底清刷 Mock，还原物理沙盒的纯净，阻止干扰其他并发用例
        if orig_psycopg2 is None:
            sys.modules.pop("psycopg2", None)
        else:
            sys.modules["psycopg2"] = orig_psycopg2
        config.set("database.password", original_db_password)

    src_session.close()


def test_db_migrator_streams_source_rows_instead_of_loading_all():
    source = open("src/db/db_migrator.py", encoding="utf-8").read()

    assert "records = sqlite_query.all()" not in source
    assert "yield_per(chunk_size)" in source

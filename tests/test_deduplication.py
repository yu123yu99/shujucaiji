import os
import pytest
import shutil
import time
from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager
from src.db.deduplication_service import LocalVectorIndex, hash_to_vector

def test_local_vector_index_precision_and_lsh():
    # 1. 初始化本地向量索引
    index = LocalVectorIndex()

    # 2. 构造测试指纹
    # 基础指纹
    hash_base = "ffffffffffffffff" # 全 1
    # 相似指纹（汉明距离为 2，翻转了第 0 和 1 位）
    hash_sim = "fffffffffffffffc"
    # 完全不同指纹（汉明距离为 32，一半是 0 一半是 1）
    hash_diff = "ffffffff00000000"

    # 3. 写入索引
    index.insert(hash_base, 100)
    index.insert(hash_sim, 101)
    index.insert(hash_diff, 102)

    # 4. 精准检索相似性
    # 检索距离在 3 以内的邻居
    results_base = index.search(hash_base, max_distance=3.0)
    matched_ids = [res[1] for res in results_base]
    assert 100 in matched_ids
    assert 101 in matched_ids
    assert 102 not in matched_ids # 距离太远

    # 5. 校验 LSH 桶加速逻辑
    # 获取 hash_base 投射的所有邻近桶 Keys
    vec_base = hash_to_vector(hash_base)
    keys_base = index._get_bucket_keys(vec_base)

    # 验证 hash_base 已经被分到它的主桶中
    primary_key = keys_base[0]
    assert any(item[1] == 100 for item in index.buckets[primary_key])

    # 6. 验证在多桶未命中时的“全局精确匹配兜底机制”
    # 假设我们故意把 hash_sim 从 LSH 桶里删除，模拟极端分桶错漏情况
    for k in list(index.buckets.keys()):
        index.buckets[k] = [item for item in index.buckets[k] if item[1] != 101]

    # 这时，只检索候选桶的话绝对找不到 ID 为 101 的节点
    # 但是因为 search() 设计了全局精确匹配安全兜底，它仍然应该成功找回 101！
    results_fallback = index.search(hash_base, max_distance=3.0)
    matched_ids_fallback = [res[1] for res in results_fallback]
    assert 101 in matched_ids_fallback
    print("[Test Vector Index] Successfully verified Cosine LSH and fallback logic.")


def test_local_vector_index_keeps_duplicate_hash_image_ids():
    index = LocalVectorIndex()
    hash_value = "ffff0000ffff0000"

    index.insert(hash_value, 100)
    index.insert(hash_value, 101)

    results = index.search(hash_value, max_distance=0.0)
    matched_ids = {result[1] for result in results}

    assert matched_ids == {100, 101}


def test_batch_image_import_sqlite(tmp_path):
    # 1. 建立临时测试配置
    config = ConfigManager("config.yaml")
    base_test_dir = str(tmp_path)

    if os.path.exists(base_test_dir):
        try:
            shutil.rmtree(base_test_dir)
        except Exception:
            pass

    os.makedirs(base_test_dir, exist_ok=True)
    config.set("database.sqlite_path", os.path.join(base_test_dir, "test_dedup_db.db"))
    config.set("database.db_type", "sqlite")

    db = DBManager(config)
    try:
        # 2. 模拟高并发批量图片导入列表
        images_to_import = [
            {"filename": "img1.jpg", "local_path": os.path.join(base_test_dir, "img1.jpg")},
            {"filename": "img2.jpg", "local_path": os.path.join(base_test_dir, "img2.jpg")},
            {"filename": "img1.jpg", "local_path": os.path.join(base_test_dir, "img1.jpg")}, # 重复路径
            {"filename": "img3.jpg", "local_path": os.path.join(base_test_dir, "img3.jpg")}
        ]

        # 3. 执行批量写入，校验去重和 ID 返回
        ids = db.add_images_batch(images_to_import)
        assert len(ids) == 4 # 一一对应返回，包含重复元素
        assert ids[0] == ids[2] # 验证重复项 ID 一致

        # 验证这 3 个 ID 在数据库中被唯一创建
        all_imgs = db.get_all_images()
        assert len(all_imgs) == 3

        # 4. 再次执行批量写入（这 3 张图片都已在数据库里）
        ids_second = db.add_images_batch(images_to_import)
        assert len(ids_second) == 4
        assert ids_second == ids
        # 第二次插入不应该增加新记录
        all_imgs_second = db.get_all_images()
        assert len(all_imgs_second) == 3

        print("[Test Bulk DB] Successfully verified add_images_batch API and deduplication.")
    finally:
        db.Session.remove()
        try:
            shutil.rmtree(base_test_dir)
        except Exception:
            pass

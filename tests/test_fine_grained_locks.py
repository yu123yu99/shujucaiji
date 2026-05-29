#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
多人协作细粒度要素级/任务类型级并发锁单元测试套件
"""
import os
import sys
import pytest

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config.config_manager import ConfigManager
from src.db.db_manager import DBManager


def test_fine_grained_concurrency_locking():
    config = ConfigManager()
    db = DBManager(config)

    # 用一个虚拟但唯一确定的 image_id 进行测试 (例如 99999)
    test_image_id = 99999

    # 1. 物理擦除可能残留的旧锁，确保测试纯净起步
    db.unlock_image_fine_grained(test_image_id, "classification", "userA")
    db.unlock_image_fine_grained(test_image_id, "classification", "userB")
    db.unlock_image_fine_grained(test_image_id, "detection", "userB")

    # 2. userA 抢占图片的 classification 分类标注锁 -> 预期成功 (True)
    assert db.lock_image_fine_grained(test_image_id, "classification", "userA") is True

    # 3. userB 在 classification 上试图加锁抢占 -> 预期失败 (False)，因为被 userA 锁定了
    assert db.lock_image_fine_grained(test_image_id, "classification", "userB") is False

    # 4. 关键要素并发：userB 并发加锁这同一张图片的 detection 检测标注锁 -> 预期成功 (True)！
    # 证明不同标注员可以并行协作同一张图片的不同标注任务，彻底破除整图粗粒度锁死！
    assert db.lock_image_fine_grained(test_image_id, "detection", "userB") is True

    # 5. 校验锁状态
    lock_state_cls = db.check_image_lock_fine_grained(test_image_id, "classification")
    assert lock_state_cls["is_locked"] is True
    assert lock_state_cls["locked_by"] == "userA"

    lock_state_det = db.check_image_lock_fine_grained(test_image_id, "detection")
    assert lock_state_det["is_locked"] is True
    assert lock_state_det["locked_by"] == "userB"

    # 6. 非拥有人解锁测试：userB 试图解锁 userA 的 classification 锁 -> 预期失败 (False)
    assert db.unlock_image_fine_grained(test_image_id, "classification", "userB") is False

    # 7. 拥有人正确解锁：userA 亲自解锁 classification -> 预期成功 (True)
    assert db.unlock_image_fine_grained(test_image_id, "classification", "userA") is True

    # 8. userB 此时再次抢占已解锁的 classification 锁 -> 预期成功 (True)
    assert db.lock_image_fine_grained(test_image_id, "classification", "userB") is True

    # 9. 最终整体清空以还原环境
    db.unlock_image_fine_grained(test_image_id, "classification", "userB")
    db.unlock_image_fine_grained(test_image_id, "detection", "userB")

    # 10. 确认完全释放
    assert db.check_image_lock_fine_grained(test_image_id, "classification")["is_locked"] is False
    assert db.check_image_lock_fine_grained(test_image_id, "detection")["is_locked"] is False
    print("Fine-grained cooperative lock test passed perfectly!")

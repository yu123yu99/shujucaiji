from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Float, Index
from sqlalchemy.orm import relationship, declarative_base
import datetime

Base = declarative_base()

class ImageModel(Base):
    __tablename__ = 'images'
    __table_args__ = (
        Index("ix_images_status_created_at", "status", "created_at"),
        Index("ix_images_hash", "image_hash"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    filename = Column(String(255), nullable=False)
    local_path = Column(String(1024), nullable=False, unique=True)
    status = Column(String(50), default='unlabeled')  # unlabeled, labeled, discarded
    image_hash = Column(String(64), nullable=True)
    uncertainty_score = Column(Float, default=0.0, nullable=True) # 记录主动学习不确定度评分(香农熵)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    locked_by = Column(String(100), nullable=True)
    locked_at = Column(DateTime, nullable=True)
    calibration_params = Column(Text, nullable=True) # 存储单张图像特有的相机雷达标定参数 (JSON 字符串)

    # 建立与标注的级联删除关系，符合物理级联设计
    annotations = relationship("AnnotationModel", back_populates="image", cascade="all, delete-orphan", passive_deletes=True)
    annotation_locks = relationship("AnnotationLockModel", back_populates="image", cascade="all, delete-orphan", passive_deletes=True)
    lidar_annotations = relationship("LidarAnnotationModel", back_populates="image", cascade="all, delete-orphan", passive_deletes=True)
    entity_locks = relationship("EntityLockModel", back_populates="image", cascade="all, delete-orphan", passive_deletes=True)

class AnnotationModel(Base):
    __tablename__ = 'annotations'
    __table_args__ = (
        Index("ix_annotations_image_type_version", "image_id", "annotation_type", "version"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    image_id = Column(Integer, ForeignKey('images.id', ondelete='CASCADE'), nullable=False)
    annotation_type = Column(String(50), nullable=False)  # classification, detection, segmentation
    label = Column(String(100), nullable=False)
    box = Column(Text, nullable=True)  # 目标检测框，存储 JSON 字符串
    polygon = Column(Text, nullable=True)  # 多边形顶点集，存储 JSON 字符串
    is_ai_prelabeled = Column(Integer, default=0)  # 1为AI预标注，0为人工
    version = Column(Integer, default=1, nullable=False) # 标注版本号，以进行增量保存与版本回滚
    confidence = Column(Float, default=1.0, nullable=True) # 预标注置信度，默认为 1.0 (人工)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    image = relationship("ImageModel", back_populates="annotations")


class VideoTaskModel(Base):
    __tablename__ = 'video_tasks'
    __table_args__ = (
        Index("ix_video_tasks_status_updated_at", "status", "updated_at"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(255), nullable=False, unique=True)
    video_path = Column(String(1024), nullable=False)
    processed_video_path = Column(String(1024), nullable=True)
    status = Column(String(50), default='processing')  # processing, completed, failed
    progress = Column(Integer, default=0)
    message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)


class SystemStatusModel(Base):
    """
    系统配置与微调状态共享数据库存储模型。
    用于在 Redis 降级单机模式下跨多 worker 进程做强一致性事务状态管理。
    """
    __tablename__ = 'system_status'

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)


class AnnotationLockModel(Base):
    """
    多人并发标注细粒度锁定模型。
    以 image_id + annotation_type 为联合唯一锁，允许不同标注员并行编辑同张图片的分类、检测、分割任务，实现多人高效率协作。
    """
    __tablename__ = 'annotation_locks'
    __table_args__ = (
        Index(
            "uq_annotation_locks_image_type",
            "image_id",
            "annotation_type",
            unique=True,
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    image_id = Column(Integer, ForeignKey('images.id', ondelete='CASCADE'), nullable=False)
    annotation_type = Column(String(50), nullable=False)
    locked_by = Column(String(100), nullable=False)
    locked_at = Column(DateTime, default=datetime.datetime.utcnow)

    image = relationship("ImageModel", back_populates="annotation_locks")


class LidarAnnotationModel(Base):
    """
    3D 激光雷达点云 Bounding Box 标注存储模型。
    """
    __tablename__ = 'lidar_annotations'
    __table_args__ = (
        Index("ix_lidar_annotations_image_version", "image_id", "version"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    image_id = Column(Integer, ForeignKey('images.id', ondelete='CASCADE'), nullable=False)
    box_pos = Column(Text, nullable=False)  # 3D 框的中心 XYZ 坐标，存 JSON 字符串，例如 '{"x": 0.0, "y": 0.0, "z": -0.5}'
    box_size = Column(Text, nullable=False) # 3D 框的长宽高尺寸，存 JSON 字符串，例如 '{"w": 1.2, "h": 2.2, "d": 1.5}'
    box_yaw = Column(Float, nullable=False)  # 3D 框的偏航航向角 (Yaw)
    label = Column(String(100), nullable=False)
    version = Column(Integer, default=1, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

    image = relationship("ImageModel", back_populates="lidar_annotations")


class EntityLockModel(Base):
    """
    3D 点云 BBox 实体级高可用锁定模型。
    在分布式场景下，若 Redis 分布式锁宕机，降级为本表记录实现跨机协同行级悲观锁。
    以 image_id + box_id 为联合唯一锁。
    """
    __tablename__ = 'entity_locks'
    __table_args__ = (
        Index(
            "uq_entity_locks_image_box",
            "image_id",
            "box_id",
            unique=True,
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    image_id = Column(Integer, ForeignKey('images.id', ondelete='CASCADE'), nullable=False)
    box_id = Column(String(100), nullable=False)
    locked_by = Column(String(100), nullable=False)
    locked_at = Column(DateTime, default=datetime.datetime.utcnow)

    image = relationship("ImageModel", back_populates="entity_locks")

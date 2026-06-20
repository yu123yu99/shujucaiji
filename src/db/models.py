from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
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
    text_payload = Column(Text, nullable=True) # 存储多标签分类、全局描述或问答载荷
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
    系统配置与异步任务状态共享数据库存储模型。
    用于在 Redis 降级单机模式下跨多 worker 进程做强一致性事务状态管理。
    """
    __tablename__ = 'system_status'

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)


class AssetWorkspaceModel(Base):
    """Top-level project/workspace boundary for modality-neutral datasets."""

    __tablename__ = "asset_workspaces"
    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_asset_workspaces_workspace_id"),
        Index("ix_asset_workspaces_status_created_at", "status", "created_at"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    workspace_id = Column(String(64), nullable=False, unique=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String(32), nullable=False)
    metadata_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )

    memberships = relationship(
        "AssetWorkspaceMembershipModel",
        back_populates="workspace",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class AssetModel(Base):
    """Modality-neutral asset registry for new platform data sources."""

    __tablename__ = "assets"
    __table_args__ = (
        UniqueConstraint("uri_hash", name="uq_assets_uri_hash"),
        Index("ix_assets_modality_status_created_at", "modality", "status", "created_at"),
        Index("ix_assets_source_type_created_at", "source_type", "created_at"),
    )

    asset_id = Column(String(64), primary_key=True)
    name = Column(String(255), nullable=False)
    uri = Column(Text, nullable=False)
    uri_hash = Column(String(64), nullable=False)
    modality = Column(String(32), nullable=False)
    mime_type = Column(String(255), nullable=True)
    status = Column(String(32), nullable=False)
    source_type = Column(String(64), nullable=False)
    source_ref = Column(String(255), nullable=True)
    parent_asset_id = Column(
        String(64),
        ForeignKey("assets.asset_id", ondelete="SET NULL"),
        nullable=True,
    )
    checksum = Column(String(128), nullable=True)
    size_bytes = Column(BigInteger, nullable=True)
    metadata_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )

    annotations = relationship(
        "AssetAnnotationModel",
        back_populates="asset",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    workspace_memberships = relationship(
        "AssetWorkspaceMembershipModel",
        back_populates="asset",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class AssetWorkspaceMembershipModel(Base):
    """Many-to-many membership between reusable assets and workspaces."""

    __tablename__ = "asset_workspace_memberships"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "asset_id",
            name="uq_asset_workspace_memberships_workspace_asset",
        ),
        Index(
            "ix_asset_workspace_memberships_workspace_created_at",
            "workspace_id",
            "created_at",
        ),
        Index(
            "ix_asset_workspace_memberships_asset_workspace",
            "asset_id",
            "workspace_id",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    workspace_id = Column(
        String(64),
        ForeignKey("asset_workspaces.workspace_id", ondelete="CASCADE"),
        nullable=False,
    )
    asset_id = Column(
        String(64),
        ForeignKey("assets.asset_id", ondelete="CASCADE"),
        nullable=False,
    )
    role = Column(String(32), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)

    workspace = relationship("AssetWorkspaceModel", back_populates="memberships")
    asset = relationship("AssetModel", back_populates="workspace_memberships")


class AssetAnnotationModel(Base):
    """Versioned JSON annotation document attached to a generic asset."""

    __tablename__ = "asset_annotations"
    __table_args__ = (
        UniqueConstraint(
            "asset_id",
            "annotation_type",
            "version",
            name="uq_asset_annotations_asset_type_version",
        ),
        Index(
            "ix_asset_annotations_asset_type_version",
            "asset_id",
            "annotation_type",
            "version",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    asset_id = Column(
        String(64),
        ForeignKey("assets.asset_id", ondelete="CASCADE"),
        nullable=False,
    )
    annotation_type = Column(String(64), nullable=False)
    label = Column(String(255), nullable=True)
    payload_json = Column(Text, nullable=False)
    source = Column(String(32), nullable=False)
    confidence = Column(Float, nullable=True)
    version = Column(Integer, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )

    asset = relationship("AssetModel", back_populates="annotations")


class DatasetVersionModel(Base):
    """Relational snapshot metadata for reusable dataset versions."""

    __tablename__ = "dataset_versions"
    __table_args__ = (
        Index("ix_dataset_versions_status_created_at", "status", "created_at"),
        Index("ix_dataset_versions_workspace_created_at", "workspace_id", "created_at"),
        Index("ix_dataset_versions_source_task", "source_task_id"),
    )

    version_id = Column(String(64), primary_key=True)
    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=False, default="")
    source_type = Column(String(64), nullable=False)
    workspace_id = Column(
        String(64),
        ForeignKey("asset_workspaces.workspace_id", ondelete="SET NULL"),
        nullable=True,
    )
    status = Column(String(32), nullable=False)
    training_ready = Column(Integer, nullable=False, default=0)
    source_task_id = Column(String(255), nullable=True)
    source_manifest_key = Column(String(255), nullable=True)
    export_format = Column(String(64), nullable=True)
    export_path = Column(Text, nullable=True)
    version_path = Column(Text, nullable=True)
    sample_count = Column(Integer, nullable=False, default=0)
    annotation_count = Column(Integer, nullable=False, default=0)
    readiness_json = Column(Text, nullable=False, default="{}")
    summary_json = Column(Text, nullable=False, default="{}")
    artifacts_json = Column(Text, nullable=False, default="{}")
    lineage_json = Column(Text, nullable=False, default="{}")
    payload_json = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )

    assets = relationship(
        "DatasetVersionAssetModel",
        back_populates="version",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="DatasetVersionAssetModel.ordinal",
    )


class DatasetVersionAssetModel(Base):
    """One frozen member sample within a reusable dataset version."""

    __tablename__ = "dataset_version_assets"
    __table_args__ = (
        UniqueConstraint(
            "version_id",
            "ordinal",
            name="uq_dataset_version_assets_version_ordinal",
        ),
        Index(
            "ix_dataset_version_assets_version_ordinal",
            "version_id",
            "ordinal",
        ),
        Index("ix_dataset_version_assets_asset", "asset_id", "version_id"),
        Index("ix_dataset_version_assets_image", "image_id", "version_id"),
        Index("ix_dataset_version_assets_modality", "modality"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    version_id = Column(
        String(64),
        ForeignKey("dataset_versions.version_id", ondelete="CASCADE"),
        nullable=False,
    )
    asset_id = Column(
        String(64),
        ForeignKey("assets.asset_id", ondelete="SET NULL"),
        nullable=True,
    )
    image_id = Column(
        Integer,
        ForeignKey("images.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_ref = Column(String(255), nullable=True)
    name = Column(String(255), nullable=True)
    uri = Column(Text, nullable=True)
    modality = Column(String(32), nullable=False)
    status = Column(String(32), nullable=True)
    ordinal = Column(Integer, nullable=False)
    annotation_count = Column(Integer, nullable=False, default=0)
    labels_json = Column(Text, nullable=False, default="[]")
    annotation_types_json = Column(Text, nullable=False, default="[]")
    sample_json = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)

    version = relationship("DatasetVersionModel", back_populates="assets")


class AssetProcessingJobModel(Base):
    """Persistent modality-neutral processing job claimed by external workers."""

    __tablename__ = "asset_processing_jobs"
    __table_args__ = (
        Index(
            "ix_asset_processing_jobs_status_priority_created_at",
            "status",
            "priority",
            "created_at",
        ),
        Index(
            "ix_asset_processing_jobs_asset_created_at",
            "asset_id",
            "created_at",
        ),
        Index(
            "ix_asset_processing_jobs_worker_status",
            "worker_id",
            "status",
        ),
        Index(
            "ix_asset_processing_jobs_status_lease_expires_at",
            "status",
            "lease_expires_at",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(64), nullable=False, unique=True)
    asset_id = Column(
        String(64),
        ForeignKey("assets.asset_id", ondelete="CASCADE"),
        nullable=False,
    )
    output_asset_id = Column(
        String(64),
        ForeignKey("assets.asset_id", ondelete="SET NULL"),
        nullable=True,
    )
    operator_name = Column(String(128), nullable=False)
    operator_version = Column(String(64), nullable=True)
    parameters_json = Column(Text, nullable=False, default="{}")
    metrics_json = Column(Text, nullable=False, default="{}")
    error_details_json = Column(Text, nullable=False, default="{}")
    status = Column(String(32), nullable=False)
    source_status = Column(String(32), nullable=False)
    priority = Column(Integer, nullable=False, default=0)
    worker_id = Column(String(128), nullable=True)
    attempt_count = Column(Integer, nullable=False)
    max_attempts = Column(Integer, nullable=False)
    message = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )
    claimed_at = Column(DateTime, nullable=True)
    heartbeat_at = Column(DateTime, nullable=True)
    lease_expires_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)


class AssetProcessingJobEventModel(Base):
    """Append-only audit event for one generic processing job lifecycle."""

    __tablename__ = "asset_processing_job_events"
    __table_args__ = (
        Index(
            "ix_asset_processing_job_events_job_created_at",
            "job_id",
            "created_at",
        ),
        Index(
            "ix_asset_processing_job_events_type_created_at",
            "event_type",
            "created_at",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(64), nullable=False, unique=True)
    job_id = Column(
        String(64),
        ForeignKey("asset_processing_jobs.job_id", ondelete="CASCADE"),
        nullable=False,
    )
    event_type = Column(String(64), nullable=False)
    worker_id = Column(String(128), nullable=True)
    message = Column(Text, nullable=True)
    details_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)


class AssetProcessingWorkerModel(Base):
    """Persistent capability and heartbeat record for external processing workers."""

    __tablename__ = "asset_processing_workers"
    __table_args__ = (
        Index("ix_asset_processing_workers_last_seen_at", "last_seen_at"),
        Index("ix_asset_processing_workers_active_job_id", "active_job_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    worker_id = Column(String(128), nullable=False, unique=True)
    display_name = Column(String(255), nullable=True)
    operators_json = Column(Text, nullable=False, default="[]")
    modalities_json = Column(Text, nullable=False, default="[]")
    metadata_json = Column(Text, nullable=False, default="{}")
    active_job_id = Column(String(64), nullable=True)
    registered_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    last_seen_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )


class StorageIntegrityScanModel(Base):
    """Persistent progress and aggregate snapshot for one storage scan."""

    __tablename__ = "storage_integrity_scans"
    __table_args__ = (
        Index("ix_storage_integrity_scans_status_updated_at", "status", "updated_at"),
        Index(
            "ix_storage_integrity_scans_completed_at",
            "completed_at",
        ),
    )

    scan_id = Column(String(64), primary_key=True)
    trigger = Column(String(32), nullable=False)
    execution_mode = Column(String(32), nullable=False, default="pending")
    status = Column(String(32), nullable=False, default="queued")
    source_revision = Column(String(128), nullable=False)
    cursor_json = Column(Text, nullable=False, default="{}")
    breakdown_json = Column(Text, nullable=False, default="{}")
    total_count = Column(Integer, nullable=False, default=0)
    processed_count = Column(Integer, nullable=False, default=0)
    available_count = Column(Integer, nullable=False, default=0)
    missing_count = Column(Integer, nullable=False, default=0)
    external_count = Column(Integer, nullable=False, default=0)
    unknown_count = Column(Integer, nullable=False, default=0)
    inaccessible_count = Column(Integer, nullable=False, default=0)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )


class StorageIntegrityCheckModel(Base):
    """Latest persisted storage check for a logical platform asset."""

    __tablename__ = "storage_integrity_checks"
    __table_args__ = (
        Index(
            "ix_storage_integrity_checks_scan_state",
            "scan_id",
            "storage_state",
        ),
        Index(
            "ix_storage_integrity_checks_kind_checked_at",
            "asset_kind",
            "checked_at",
        ),
    )

    asset_id = Column(String(320), primary_key=True)
    asset_kind = Column(String(32), nullable=False)
    name = Column(String(255), nullable=False)
    uri = Column(Text, nullable=False)
    uri_hash = Column(String(64), nullable=False)
    storage_state = Column(String(32), nullable=False)
    quality_flags_json = Column(Text, nullable=False, default="[]")
    scan_id = Column(
        String(64),
        ForeignKey("storage_integrity_scans.scan_id", ondelete="CASCADE"),
        nullable=False,
    )
    checked_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )


class CrawlerSessionProfileModel(Base):
    __tablename__ = "crawler_session_profiles"
    __table_args__ = (
        Index(
            "ix_crawler_session_profiles_enabled_updated_at",
            "enabled",
            "updated_at",
        ),
    )

    profile_id = Column(String(64), primary_key=True)
    label = Column(String(255), nullable=False)
    allowed_domains = Column(Text, nullable=False)
    encrypted_state = Column(LargeBinary, nullable=False)
    enabled = Column(Integer, nullable=False, default=1)
    source = Column(String(32), nullable=False, default="import")
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )
    last_verified_at = Column(DateTime, nullable=True)
    last_verification_status = Column(
        String(32),
        nullable=False,
        default="not_verified",
    )


class CrawlerSiteProfileModel(Base):
    __tablename__ = "crawler_site_profiles"
    __table_args__ = (
        Index("ix_crawler_site_profiles_enabled_updated_at", "enabled", "updated_at"),
        Index("ix_crawler_site_profiles_domain", "domain"),
    )

    profile_id = Column(String(64), primary_key=True)
    label = Column(String(255), nullable=False)
    description = Column(Text, nullable=False, default="")
    domain = Column(String(255), nullable=False)
    config_json = Column(Text, nullable=False)
    enabled = Column(Integer, nullable=False, default=1)
    source = Column(String(32), nullable=False, default="preflight")
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )


class CrawlerJobModel(Base):
    __tablename__ = "crawler_jobs"
    __table_args__ = (
        Index("ix_crawler_jobs_status_updated_at", "status", "updated_at"),
        Index("ix_crawler_jobs_media_type_created_at", "media_type", "created_at"),
        Index("ix_crawler_jobs_status_next_attempt_at", "status", "next_attempt_at"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(64), nullable=False, unique=True)
    media_type = Column(String(32), nullable=False)
    target_url = Column(Text, nullable=False)
    status = Column(String(32), nullable=False, default="running")
    stage = Column(String(64), nullable=True)
    message = Column(Text, nullable=True)
    request_options_json = Column(Text, nullable=False, default="{}")
    source_governance_json = Column(Text, nullable=False, default="{}")
    diagnostics_json = Column(Text, nullable=False, default="{}")
    manifest_path = Column(String(1024), nullable=True)
    saved_count = Column(Integer, nullable=False, default=0)
    imported_count = Column(Integer, nullable=False, default=0)
    attempt_count = Column(Integer, nullable=False, default=0)
    max_attempts = Column(Integer, nullable=False, default=1)
    next_attempt_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.datetime.utcnow)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=datetime.datetime.utcnow,
        onupdate=datetime.datetime.utcnow,
    )
    completed_at = Column(DateTime, nullable=True)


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

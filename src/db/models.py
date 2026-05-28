from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey
from sqlalchemy.orm import relationship, declarative_base
import datetime

Base = declarative_base()

class ImageModel(Base):
    __tablename__ = 'images'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    filename = Column(String(255), nullable=False)
    local_path = Column(String(1024), nullable=False, unique=True)
    status = Column(String(50), default='unlabeled')  # unlabeled, labeled, discarded
    image_hash = Column(String(64), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    
    # 建立与标注的级联删除关系，符合物理级联设计
    annotations = relationship("AnnotationModel", back_populates="image", cascade="all, delete-orphan", passive_deletes=True)

class AnnotationModel(Base):
    __tablename__ = 'annotations'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    image_id = Column(Integer, ForeignKey('images.id', ondelete='CASCADE'), nullable=False)
    annotation_type = Column(String(50), nullable=False)  # classification, detection, segmentation
    label = Column(String(100), nullable=False)
    box = Column(Text, nullable=True)  # 目标检测框，存储 JSON 字符串
    polygon = Column(Text, nullable=True)  # 多边形顶点集，存储 JSON 字符串
    is_ai_prelabeled = Column(Integer, default=0)  # 1为AI预标注，0为人工
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)
    
    image = relationship("ImageModel", back_populates="annotations")


class VideoTaskModel(Base):
    __tablename__ = 'video_tasks'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String(255), nullable=False, unique=True)
    video_path = Column(String(1024), nullable=False)
    processed_video_path = Column(String(1024), nullable=True)
    status = Column(String(50), default='processing')  # processing, completed, failed
    progress = Column(Integer, default=0)
    message = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow)

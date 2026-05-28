import cv2
import numpy as np
import random
import os
import json
from typing import List, Dict, Any, Tuple

class DataAugmenter:
    """
    通用目标检测与实例分割数据集自适应增强器。
    支持对图像、目标框 (Box) 及多边形轮廓 (Polygon) 同步执行随机增强变换（翻转、对比度、噪点等），消除过拟合。
    符合单一职责与开闭原则。
    """
    def __init__(self, config_manager: Any):
        self.config = config_manager
        
        # 将所有的增强扰动范围解耦至全局配置，拒绝硬编码
        self.brightness_min = float(self.config.get("data_augmentation.brightness_min", 0.8))
        self.brightness_max = float(self.config.get("data_augmentation.brightness_max", 1.2))
        self.brightness_beta_min = int(self.config.get("data_augmentation.brightness_beta_min", -15))
        self.brightness_beta_max = int(self.config.get("data_augmentation.brightness_beta_max", 15))
        self.blur_kchoices = self.config.get("data_augmentation.blur_kernel_choices", [3, 5])
        self.noise_std = float(self.config.get("data_augmentation.noise_std", 5.0))
        self.flip_prob = float(self.config.get("data_augmentation.flip_prob", 0.5))

    def _random_brightness_contrast(self, image: np.ndarray) -> np.ndarray:
        """随机亮度和对比度抖动"""
        alpha = random.uniform(self.brightness_min, self.brightness_max)  # 对比度
        beta = random.randint(self.brightness_beta_min, self.brightness_beta_max)    # 亮度
        augmented = cv2.convertScaleAbs(image, alpha=alpha, beta=beta)
        return augmented

    def _random_blur_noise(self, image: np.ndarray) -> np.ndarray:
        """随机添加轻微高斯模糊或高斯噪声"""
        op = random.choice(["blur", "noise", "none"])
        if op == "blur":
            kernel_size = random.choice(self.blur_kchoices)
            return cv2.GaussianBlur(image, (kernel_size, kernel_size), 0)
        elif op == "noise":
            noise = np.random.normal(0, self.noise_std, image.shape).astype(np.int16)
            augmented = np.clip(image.astype(np.int16) + noise, 0, 255).astype(np.uint8)
            return augmented
        return image

    def _horizontal_flip(self, image: np.ndarray, bboxes: List[Dict[str, Any]]) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
        """水平镜像翻转图像及对应的 Bounding Box / Polygon 坐标点"""
        flipped_img = cv2.flip(image, 1)
        flipped_bboxes = []
        
        for bbox in bboxes:
            new_bbox = bbox.copy()
            
            # 1. 翻转 Bounding Box [ymin, xmin, ymax, xmax]
            if bbox.get("box"):
                ymin, xmin, ymax, xmax = bbox["box"]
                new_bbox["box"] = [ymin, 1.0 - xmax, ymax, 1.0 - xmin]
                
            # 2. 翻转多边形轮廓点集 [[x1, y1], [x2, y2], ...]
            if bbox.get("polygon"):
                polygon = bbox["polygon"]
                new_bbox["polygon"] = [[1.0 - pt[0], pt[1]] for pt in polygon]
                
            flipped_bboxes.append(new_bbox)
            
        return flipped_img, flipped_bboxes

    def _vertical_flip(self, image: np.ndarray, bboxes: List[Dict[str, Any]]) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
        """垂直镜像翻转图像及对应的 Bounding Box / Polygon 坐标点"""
        flipped_img = cv2.flip(image, 0)
        flipped_bboxes = []
        
        for bbox in bboxes:
            new_bbox = bbox.copy()
            
            # 1. 翻转 Bounding Box [ymin, xmin, ymax, xmax]
            if bbox.get("box"):
                ymin, xmin, ymax, xmax = bbox["box"]
                new_bbox["box"] = [1.0 - ymax, xmin, 1.0 - ymin, xmax]
                
            # 2. 翻转多边形轮廓点集 [[x1, y1], [x2, y2], ...]
            if bbox.get("polygon"):
                polygon = bbox["polygon"]
                new_bbox["polygon"] = [[pt[0], 1.0 - pt[1]] for pt in polygon]
                
            flipped_bboxes.append(new_bbox)
            
        return flipped_img, flipped_bboxes

    def augment_sample(self, image_path: str, bboxes: List[Dict[str, Any]], output_dir: str, index: int) -> Tuple[str, List[Dict[str, Any]]]:
        """
        对单张样本图进行随机在线增强，并把增强后的图像写入输出目录。
        """
        image = cv2.imread(image_path)
        if image is None:
            raise ValueError(f"Failed to read image for augmentation: {image_path}")
            
        # 拷贝避免破坏原始列表
        aug_bboxes = [b.copy() for b in bboxes]
        aug_img = image.copy()
        
        # 1. 随机执行水平翻转
        if random.random() > self.flip_prob:
            aug_img, aug_bboxes = self._horizontal_flip(aug_img, aug_bboxes)
            
        # 2. 随机执行垂直翻转
        if random.random() > self.flip_prob:
            aug_img, aug_bboxes = self._vertical_flip(aug_img, aug_bboxes)
            
        # 3. 亮度和对比度扰动
        aug_img = self._random_brightness_contrast(aug_img)
        
        # 4. 噪点与平滑抖动
        aug_img = self._random_blur_noise(aug_img)
        
        # 5. 保存增强后的图片
        os.makedirs(output_dir, exist_ok=True)
        base_name = os.path.basename(image_path)
        name, ext = os.path.splitext(base_name)
        
        aug_filename = f"aug_{name}_{index}{ext}"
        aug_image_path = os.path.join(output_dir, aug_filename)
        cv2.imwrite(aug_image_path, aug_img)
        
        return aug_image_path, aug_bboxes

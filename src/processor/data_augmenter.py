import os
import random
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np


class DataAugmenter:
    """同步增强图像及其检测框/多边形标注。"""

    def __init__(self, config: Any):
        self._brightness_min = float(self._required(config, "data_augmentation.brightness_min"))
        self._brightness_max = float(self._required(config, "data_augmentation.brightness_max"))
        self._brightness_beta_min = int(
            self._required(config, "data_augmentation.brightness_beta_min")
        )
        self._brightness_beta_max = int(
            self._required(config, "data_augmentation.brightness_beta_max")
        )
        self._blur_kernel_choices = [
            int(value)
            for value in self._required(config, "data_augmentation.blur_kernel_choices")
        ]
        self._noise_std = float(self._required(config, "data_augmentation.noise_std"))
        self._flip_probability = float(self._required(config, "data_augmentation.flip_prob"))
        self._output_prefix = str(
            self._required(config, "data_augmentation.output_prefix")
        )

    def _random_brightness_contrast(self, image: np.ndarray) -> np.ndarray:
        alpha = random.uniform(self._brightness_min, self._brightness_max)
        beta = random.randint(self._brightness_beta_min, self._brightness_beta_max)
        return cv2.convertScaleAbs(image, alpha=alpha, beta=beta)

    def _random_blur_noise(self, image: np.ndarray) -> np.ndarray:
        operation = random.choice(("blur", "noise", "none"))
        if operation == "blur":
            kernel_size = random.choice(self._blur_kernel_choices)
            return cv2.GaussianBlur(image, (kernel_size, kernel_size), 0)
        if operation == "noise":
            noise = np.random.normal(0, self._noise_std, image.shape).astype(np.int16)
            return np.clip(image.astype(np.int16) + noise, 0, 255).astype(np.uint8)
        return image

    @staticmethod
    def _horizontal_flip(
        image: np.ndarray,
        annotations: List[Dict[str, Any]],
    ) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
        flipped_annotations = []
        for annotation in annotations:
            transformed = annotation.copy()
            if annotation.get("box"):
                ymin, xmin, ymax, xmax = annotation["box"]
                transformed["box"] = [ymin, 1.0 - xmax, ymax, 1.0 - xmin]
            if annotation.get("polygon"):
                transformed["polygon"] = [
                    [1.0 - point[0], point[1]]
                    for point in annotation["polygon"]
                ]
            flipped_annotations.append(transformed)
        return cv2.flip(image, 1), flipped_annotations

    @staticmethod
    def _vertical_flip(
        image: np.ndarray,
        annotations: List[Dict[str, Any]],
    ) -> Tuple[np.ndarray, List[Dict[str, Any]]]:
        flipped_annotations = []
        for annotation in annotations:
            transformed = annotation.copy()
            if annotation.get("box"):
                ymin, xmin, ymax, xmax = annotation["box"]
                transformed["box"] = [1.0 - ymax, xmin, 1.0 - ymin, xmax]
            if annotation.get("polygon"):
                transformed["polygon"] = [
                    [point[0], 1.0 - point[1]]
                    for point in annotation["polygon"]
                ]
            flipped_annotations.append(transformed)
        return cv2.flip(image, 0), flipped_annotations

    def augment_sample(
        self,
        image_path: str,
        annotations: List[Dict[str, Any]],
        output_dir: str,
        index: int,
    ) -> Tuple[str, List[Dict[str, Any]]]:
        image = cv2.imread(image_path)
        if image is None:
            raise ValueError(f"Failed to read image for augmentation: {image_path}")

        augmented_image = image.copy()
        augmented_annotations = [annotation.copy() for annotation in annotations]
        if random.random() < self._flip_probability:
            augmented_image, augmented_annotations = self._horizontal_flip(
                augmented_image,
                augmented_annotations,
            )
        if random.random() < self._flip_probability:
            augmented_image, augmented_annotations = self._vertical_flip(
                augmented_image,
                augmented_annotations,
            )

        augmented_image = self._random_brightness_contrast(augmented_image)
        augmented_image = self._random_blur_noise(augmented_image)

        os.makedirs(output_dir, exist_ok=True)
        source_name, extension = os.path.splitext(os.path.basename(image_path))
        output_path = os.path.join(
            output_dir,
            f"{self._output_prefix}{source_name}_{index}{extension}",
        )
        if not cv2.imwrite(output_path, augmented_image):
            raise OSError(f"Failed to write augmented image: {output_path}")
        return output_path, augmented_annotations

    @staticmethod
    def _required(config: Any, key: str) -> Any:
        value = config.get(key)
        if value is None or value == "":
            raise ValueError(f"Missing required configuration: {key}")
        return value

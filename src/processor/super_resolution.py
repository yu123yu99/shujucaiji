import cv2
import numpy as np
from src.config.config_manager import ConfigManager
from src.processor.base_processor import BaseImageProcessor

class SuperResolutionProcessor(BaseImageProcessor):
    """
    自适应保边引导双边超分辨率重建处理器。
    使用 Lanczos4 多尺度高级插值获得图像基座。
    利用双边滤波 (Bilateral Filter) 实现背景降噪并保持大尺度边缘。
    利用自适应引导滤波 (Guided Filter) 精确提取、增强高频细小边缘。
    在明度通道 (LAB-L) 附加 CLAHE 进行局部自适应对比度强化，抑制边缘光晕伪影。
    """
    
    def __init__(self, config_manager: ConfigManager, scale: float = None, sharpen: bool = True):
        self.config = config_manager
        # 默认超分倍数（如 2.0 代表分辨率宽高翻倍）
        self.scale = scale if scale is not None else self.config.get("processors.super_resolution.default_scale", 2.0)
        self.sharpen = sharpen
        self.bilateral_weight = float(self.config.get("processors.super_resolution.bilateral_weight", 0.7))
        self.guided_weight = float(self.config.get("processors.super_resolution.guided_weight", 0.3))

    def _guided_filter(self, I: np.ndarray, p: np.ndarray, r: int, eps: float) -> np.ndarray:
        """
        快速自适应引导滤波 (Guided Filter) 实现。
        以 I 为引导图，平滑 p，过滤高频并分离精细边缘。
        """
        I_f = I.astype(np.float32) / 255.0
        p_f = p.astype(np.float32) / 255.0
        
        # 快速求盒均值
        mean_I = cv2.boxFilter(I_f, -1, (r, r))
        mean_p = cv2.boxFilter(p_f, -1, (r, r))
        mean_Ip = cv2.boxFilter(I_f * p_f, -1, (r, r))
        
        cov_Ip = mean_Ip - mean_I * mean_p
        
        mean_II = cv2.boxFilter(I_f * I_f, -1, (r, r))
        var_I = mean_II - mean_I * mean_I
        
        a = cov_Ip / (var_I + eps)
        b = mean_p - a * mean_I
        
        mean_a = cv2.boxFilter(a, -1, (r, r))
        mean_b = cv2.boxFilter(b, -1, (r, r))
        
        q = mean_a * I_f + mean_b
        return (q * 255.0).clip(0, 255).astype(np.uint8)

    def process(self, image: np.ndarray) -> np.ndarray:
        if image is None:
            raise ValueError("Input image is None")
            
        h, w = image.shape[:2]
        new_w = int(w * self.scale)
        new_h = int(h * self.scale)
        
        # 1. 基座插值：使用 Lanczos-4 获得高质量的初步放大版基图
        sr_img = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LANCZOS4)
        
        if not self.sharpen:
            return sr_img
            
        # 2. 对明度通道使用 CLAHE 提升局部纹理对比度（防止色彩扭曲）
        is_color = len(sr_img.shape) == 3 and sr_img.shape[2] == 3
        if is_color:
            lab = cv2.cvtColor(sr_img, cv2.COLOR_BGR2LAB)
            l_ch, a_ch, b_ch = cv2.split(lab)
            
            clip_limit = float(self.config.get("processors.super_resolution.clahe_clip_limit", 2.0))
            grid_size = int(self.config.get("processors.super_resolution.clahe_grid_size", 8))
            clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(grid_size, grid_size))
            l_enhanced = clahe.apply(l_ch)
            
            sr_img = cv2.merge((l_enhanced, a_ch, b_ch))
            sr_img = cv2.cvtColor(sr_img, cv2.COLOR_LAB2BGR)
        else:
            clip_limit = float(self.config.get("processors.super_resolution.clahe_clip_limit", 2.0))
            grid_size = int(self.config.get("processors.super_resolution.clahe_grid_size", 8))
            clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(grid_size, grid_size))
            sr_img = clahe.apply(sr_img)

        # 3. 双边滤波保边平噪
        b_d = int(self.config.get("processors.super_resolution.bilateral_d", 9))
        b_sigma_color = float(self.config.get("processors.super_resolution.bilateral_sigma_color", 75.0))
        b_sigma_space = float(self.config.get("processors.super_resolution.bilateral_sigma_space", 75.0))
        
        bilateral = cv2.bilateralFilter(sr_img, b_d, b_sigma_color, b_sigma_space)

        # 4. 引导滤波提取精细边缘分量并进行高频自适应融合
        g_r = int(self.config.get("processors.super_resolution.guided_radius", 8))
        g_eps = float(self.config.get("processors.super_resolution.guided_eps", 0.04))
        
        if is_color:
            guided_channels = []
            for ch in range(3):
                guided = self._guided_filter(sr_img[:, :, ch], bilateral[:, :, ch], g_r, g_eps)
                guided_channels.append(guided)
            guided_merged = cv2.merge(guided_channels)
            
            # 以指定权重混合平滑保边图与高频细节图，达到清晰而不生硬的边缘质感
            final_img = cv2.addWeighted(bilateral, self.bilateral_weight, guided_merged, self.guided_weight, 0)
        else:
            guided = self._guided_filter(sr_img, bilateral, g_r, g_eps)
            final_img = cv2.addWeighted(bilateral, self.bilateral_weight, guided, self.guided_weight, 0)
            
        return final_img

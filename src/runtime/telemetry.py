from typing import Any, Dict

from src.config.config_manager import ConfigManager


_MEBIBYTE = 1024 * 1024


def collect_system_telemetry(config: ConfigManager) -> Dict[str, Any]:
    telemetry: Dict[str, Any] = {
        "cpu": None,
        "ram_used": None,
        "ram_total": None,
        "gpu": None,
        "vram_used": None,
        "vram_total": None,
        "fps": None,
    }

    try:
        import psutil

        memory = psutil.virtual_memory()
        telemetry.update({
            "cpu": round(float(psutil.cpu_percent()), 1),
            "ram_used": int(memory.used // _MEBIBYTE),
            "ram_total": int(memory.total // _MEBIBYTE),
        })
    except Exception:
        pass

    try:
        import torch

        if torch.cuda.is_available():
            device_index = int(config.get("celery.telemetry.gpu_device_index", 0))
            total_memory = int(
                torch.cuda.get_device_properties(device_index).total_memory // _MEBIBYTE
            )
            used_memory = int(torch.cuda.memory_reserved(device_index) // _MEBIBYTE)
            utilization = None
            utilization_reader = getattr(torch.cuda, "utilization", None)
            if callable(utilization_reader):
                utilization = round(float(utilization_reader(device_index)), 1)
            telemetry.update({
                "gpu": utilization,
                "vram_used": used_memory,
                "vram_total": total_memory,
            })
    except Exception:
        pass

    return telemetry

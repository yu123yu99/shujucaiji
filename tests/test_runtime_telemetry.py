from types import SimpleNamespace
from pathlib import Path

from src.config.config_manager import ConfigManager
from src.runtime.telemetry import collect_system_telemetry
from src.api.routes.config import _provider_is_configured


def test_collect_system_telemetry_uses_observed_values(monkeypatch):
    fake_psutil = SimpleNamespace(
        cpu_percent=lambda: 37.25,
        virtual_memory=lambda: SimpleNamespace(
            used=2 * 1024 * 1024,
            total=8 * 1024 * 1024,
        ),
    )
    fake_cuda = SimpleNamespace(
        is_available=lambda: True,
        get_device_properties=lambda index: SimpleNamespace(
            total_memory=16 * 1024 * 1024
        ),
        memory_reserved=lambda index: 4 * 1024 * 1024,
        utilization=lambda index: 62.5,
    )
    fake_torch = SimpleNamespace(cuda=fake_cuda)
    monkeypatch.setitem(__import__("sys").modules, "psutil", fake_psutil)
    monkeypatch.setitem(__import__("sys").modules, "torch", fake_torch)

    telemetry = collect_system_telemetry(ConfigManager())

    assert telemetry == {
        "cpu": 37.2,
        "ram_used": 2,
        "ram_total": 8,
        "gpu": 62.5,
        "vram_used": 4,
        "vram_total": 16,
        "fps": None,
    }


def test_celery_heartbeat_does_not_generate_random_telemetry():
    source = Path("src/trainer/celery_app.py").read_text(encoding="utf-8")
    heartbeat_source = source.split("def heartbeat_sender", 1)[1].split(
        "threading.Thread", 1
    )[0]
    assert "random.uniform" not in heartbeat_source
    assert "collect_system_telemetry" in heartbeat_source


def test_provider_status_distinguishes_unconfigured_credentials():
    config = ConfigManager()
    config.set("models.api.openai.api_key", "YOUR_OPENAI_API_KEY")
    assert _provider_is_configured(config, "openai") is False

    config.set("models.api.openai.api_key", "configured-secret")
    assert _provider_is_configured(config, "openai") is True

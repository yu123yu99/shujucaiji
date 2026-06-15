from typing import Any, Mapping


class RequestScopedConfig:
    """Read-only config overlay for one crawler request."""

    def __init__(self, base_config: Any, overrides: Mapping[str, Any] | None = None):
        self._base_config = base_config
        self._overrides = {
            key: value
            for key, value in (overrides or {}).items()
            if value is not None
        }

    def get(self, key_path: str, default: Any = None) -> Any:
        if key_path in self._overrides:
            return self._overrides[key_path]
        return self._base_config.get(key_path, default)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._base_config, name)

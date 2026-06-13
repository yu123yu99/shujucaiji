from src.config.config_manager import ConfigManager


DATABASE_FIELD_ENV_KEYS = (
    "DATABASE_DB_TYPE",
    "DATABASE_HOST",
    "DATABASE_PORT",
    "DATABASE_USER",
    "DATABASE_PASSWORD",
    "DATABASE_NAME",
)


def _clear_database_field_env(monkeypatch, keep=()):
    for key in DATABASE_FIELD_ENV_KEYS:
        if key not in keep:
            monkeypatch.delenv(key, raising=False)


def test_database_url_overrides_database_fields(monkeypatch):
    config = ConfigManager()
    _clear_database_field_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "postgresql://docker_user:p%40ss@db.internal:6543/prod_db")

    assert config.get("database.db_type") == "postgresql"
    assert config.get("database.host") == "db.internal"
    assert config.get("database.port") == 6543
    assert config.get("database.user") == "docker_user"
    assert config.get("database.password") == "p@ss"
    assert config.get("database.name") == "prod_db"


def test_main_config_does_not_store_database_password(monkeypatch):
    config = ConfigManager("config.yaml")
    _clear_database_field_env(monkeypatch)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert "password" not in config.raw_config.get("database", {})
    assert config.get("database.password") is None


def test_specific_database_env_overrides_database_url(monkeypatch):
    config = ConfigManager()
    _clear_database_field_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", "postgresql://docker_user:p%40ss@db.internal:6543/prod_db")
    monkeypatch.setenv("DATABASE_PASSWORD", "specific-secret")

    assert config.get("database.password") == "specific-secret"


def test_sensitive_placeholder_values_are_treated_as_missing(monkeypatch):
    config = ConfigManager()
    original_db_password = config.raw_config.get("database", {}).get("password")
    original_openai_key = config.raw_config.get("models", {}).get("api", {}).get("openai", {}).get("api_key")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_PASSWORD", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    try:
        config.set("database.password", "YOUR_POSTGRES_PASSWORD")
        config.set("models.api.openai.api_key", "YOUR_OPENAI_KEY")

        assert config.get("database.password") is None
        assert config.get("models.api.openai.api_key", "") == ""
    finally:
        config.set("database.password", original_db_password)
        config.set("models.api.openai.api_key", original_openai_key)


def test_env_values_override_sensitive_placeholders(monkeypatch):
    config = ConfigManager()
    original_db_password = config.raw_config.get("database", {}).get("password")
    monkeypatch.setenv("DATABASE_PASSWORD", "local-real-password")

    try:
        config.set("database.password", "YOUR_POSTGRES_PASSWORD")

        assert config.get("database.password") == "local-real-password"
    finally:
        config.set("database.password", original_db_password)


def test_sensitive_numeric_env_values_stay_strings(monkeypatch):
    config = ConfigManager()
    _clear_database_field_env(monkeypatch, keep=("DATABASE_PASSWORD",))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_PASSWORD", "001234")

    value = config.get("database.password")

    assert value == "001234"
    assert isinstance(value, str)


def test_redis_url_overrides_celery_urls(monkeypatch):
    config = ConfigManager()
    redis_url = "redis+sentinel://sentinel-1:26379,sentinel-2:26379/mymaster/0"
    monkeypatch.setenv("REDIS_URL", redis_url)

    assert config.get("celery.broker_url") == redis_url
    assert config.get("celery.result_backend") == redis_url


def test_explicit_non_default_config_path_reloads_singleton(tmp_path, monkeypatch):
    monkeypatch.delenv("API_KEYS_PATH", raising=False)
    local_keys_path = tmp_path / "api_keys.yaml"
    config_path = tmp_path / "custom_config.yaml"
    config_path.write_text(
        "\n".join(
            [
                "secrets:",
                f"  api_keys_path: {local_keys_path.as_posix()}",
                "server:",
                "  port: 9123",
            ]
        ),
        encoding="utf-8",
    )

    config = ConfigManager(str(config_path))

    assert config.get("server.port") == 9123

from src.config.config_manager import ConfigManager


def test_database_url_overrides_database_fields(monkeypatch):
    config = ConfigManager()
    monkeypatch.setenv("DATABASE_URL", "postgresql://docker_user:p%40ss@db.internal:6543/prod_db")

    assert config.get("database.db_type") == "postgresql"
    assert config.get("database.host") == "db.internal"
    assert config.get("database.port") == 6543
    assert config.get("database.user") == "docker_user"
    assert config.get("database.password") == "p@ss"
    assert config.get("database.name") == "prod_db"


def test_specific_database_env_overrides_database_url(monkeypatch):
    config = ConfigManager()
    monkeypatch.setenv("DATABASE_URL", "postgresql://docker_user:p%40ss@db.internal:6543/prod_db")
    monkeypatch.setenv("DATABASE_PASSWORD", "specific-secret")

    assert config.get("database.password") == "specific-secret"


def test_redis_url_overrides_celery_urls(monkeypatch):
    config = ConfigManager()
    redis_url = "redis+sentinel://sentinel-1:26379,sentinel-2:26379/mymaster/0"
    monkeypatch.setenv("REDIS_URL", redis_url)

    assert config.get("celery.broker_url") == redis_url
    assert config.get("celery.result_backend") == redis_url

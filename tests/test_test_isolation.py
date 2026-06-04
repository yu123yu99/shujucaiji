from src.config.config_manager import ConfigManager
from pathlib import Path


def test_pytest_database_isolation_uses_sqlite():
    config = ConfigManager()
    sqlite_path = config.get("database.sqlite_path", "").replace("\\", "/")

    assert config.get("database.db_type") == "sqlite"
    assert sqlite_path.endswith(".db")
    assert "data/test_" not in sqlite_path


def test_tests_do_not_write_repo_fixed_temp_paths():
    tests_dir = Path(__file__).resolve().parent
    forbidden_patterns = (
        "data/test_",
        "tests/temp_test_",
    )
    offenders = []

    for path in tests_dir.glob("test_*.py"):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        for pattern in forbidden_patterns:
            if pattern in text:
                offenders.append(f"{path.name}: {pattern}")

    assert offenders == []

from src.config import redis_client


class DummyConfig:
    def __init__(self, retry_interval=0.0):
        self.retry_interval = retry_interval

    def get(self, key, default=None):
        values = {
            "celery.broker_url": "redis://127.0.0.1:6379/0",
            "celery.redis_reconnect_interval_seconds": self.retry_interval,
        }
        return values.get(key, default)


class FakeSocket:
    def __init__(self, connect_result=0):
        self.connect_result = connect_result

    def settimeout(self, _timeout):
        pass

    def connect_ex(self, _address):
        return self.connect_result

    def close(self):
        pass


class FakeRedis:
    def __init__(self, **_kwargs):
        self.ping_count = 0

    def ping(self):
        self.ping_count += 1
        return True


def teardown_function():
    redis_client.reset_redis_client()


def test_in_memory_mock_is_not_physical_redis():
    mock = redis_client.InMemoryRedisMock()

    assert redis_client.is_physical_redis_client(mock) is False


def test_parse_sentinel_url_supports_multiple_nodes():
    sentinels, master_name, db_num = redis_client._parse_sentinel_url(
        "redis+sentinel://node1:26379,node2:26380/mymaster/2"
    )

    assert sentinels == [("node1", 26379), ("node2", 26380)]
    assert master_name == "mymaster"
    assert db_num == 2


def test_redis_client_has_single_public_factory_definition():
    source = redis_client.__loader__.get_source(redis_client.__name__)

    assert source.count("def get_redis_client(") == 1


def test_cached_mock_retries_and_promotes_to_physical_redis(monkeypatch):
    redis_client.reset_redis_client()
    redis_client._redis_conn = redis_client.InMemoryRedisMock()
    redis_client._last_mock_retry_at = 0.0

    monkeypatch.setattr(redis_client, "ConfigManager", lambda: DummyConfig())
    monkeypatch.setattr(redis_client.socket, "socket", lambda *_args, **_kwargs: FakeSocket())
    monkeypatch.setattr(redis_client.redis, "Redis", FakeRedis)

    client = redis_client.get_redis_client()

    assert isinstance(client, FakeRedis)
    assert redis_client.is_physical_redis_client(client) is True

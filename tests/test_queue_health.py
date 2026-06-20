from src.runtime.queue_health import is_redis_available


def test_redis_availability_uses_host_and_port_from_broker_url(monkeypatch):
    captured = {}

    class FakeSocket:
        def close(self):
            captured["closed"] = True

    def fake_create_connection(address, timeout):
        captured["address"] = address
        captured["timeout"] = timeout
        return FakeSocket()

    monkeypatch.setattr("src.runtime.queue_health.socket.create_connection", fake_create_connection)

    assert is_redis_available("redis://queue.internal:6381/2") is True
    assert captured == {
        "address": ("queue.internal", 6381),
        "timeout": 1.0,
        "closed": True,
    }


def test_redis_availability_supports_sentinel_and_returns_false_on_connection_error(monkeypatch):
    attempts = []

    def fake_create_connection(address, timeout):
        attempts.append((address, timeout))
        raise OSError("offline")

    monkeypatch.setattr("src.runtime.queue_health.socket.create_connection", fake_create_connection)

    assert is_redis_available("redis+sentinel://sentinel-a:26380,sentinel-b:26381/service") is False
    assert attempts == [(('sentinel-a', 26380), 1.0)]

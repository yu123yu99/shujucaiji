import socket

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from src.config.config_manager import ConfigManager


def _request(headers=None):
    raw_headers = [
        (key.lower().encode("latin-1"), value.encode("latin-1"))
        for key, value in (headers or {}).items()
    ]
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/images",
            "headers": raw_headers,
            "client": ("127.0.0.1", 50000),
            "server": ("127.0.0.1", 8000),
            "scheme": "http",
        }
    )


def test_remote_bind_requires_authentication():
    from src.security.auth import validate_security_configuration

    config = ConfigManager()
    config.set("server.host", "0.0.0.0")
    config.set("server.auth.enabled", False)
    config.set("server.allow_origins", ["http://127.0.0.1:5173"])

    with pytest.raises(ValueError, match="authentication"):
        validate_security_configuration(config)


def test_remote_bind_rejects_wildcard_cors_even_with_auth():
    from src.security.auth import validate_security_configuration

    config = ConfigManager()
    config.set("server.host", "0.0.0.0")
    config.set("server.auth.enabled", True)
    config.set("server.auth.api_key", "read-key")
    config.set("server.auth.admin_api_key", "admin-key")
    config.set("server.allow_origins", ["*"])

    with pytest.raises(ValueError, match="wildcard CORS"):
        validate_security_configuration(config)


def test_api_auth_accepts_read_key_and_admin_key():
    from src.security.auth import authorize_request

    config = ConfigManager()
    config.set("server.auth.enabled", True)
    config.set("server.auth.api_key", "read-key")
    config.set("server.auth.admin_api_key", "admin-key")

    assert authorize_request(_request({"Authorization": "Bearer read-key"}), config) == "reader"
    assert authorize_request(_request({"X-API-Key": "admin-key"}), config) == "admin"


def test_admin_auth_rejects_read_key():
    from src.security.auth import authorize_request

    config = ConfigManager()
    config.set("server.auth.enabled", True)
    config.set("server.auth.api_key", "read-key")
    config.set("server.auth.admin_api_key", "admin-key")

    with pytest.raises(HTTPException) as exc:
        authorize_request(_request({"Authorization": "Bearer read-key"}), config, admin=True)

    assert exc.value.status_code == 403


def test_safe_filename_rejects_path_traversal():
    from src.security.path_policy import safe_filename

    with pytest.raises(ValueError, match="filename"):
        safe_filename("../outside.mp4")

    with pytest.raises(ValueError, match="filename"):
        safe_filename(r"..\outside.mp4")


def test_resolve_path_inside_rejects_outside_root(tmp_path):
    from src.security.path_policy import resolve_path_inside

    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.mp4"
    outside.write_bytes(b"video")

    with pytest.raises(ValueError, match="outside"):
        resolve_path_inside(outside, [allowed], must_exist=True)


def test_url_policy_rejects_private_and_loopback_addresses(monkeypatch):
    from src.security.url_policy import OutboundURLPolicy

    config = ConfigManager()
    config.set("crawler.security.allow_private_networks", False)
    policy = OutboundURLPolicy(config)

    with pytest.raises(ValueError, match="private"):
        policy.validate("http://127.0.0.1/internal")

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.7", 80))
        ],
    )
    with pytest.raises(ValueError, match="private"):
        policy.validate("https://example.test/image.jpg")


def test_url_policy_accepts_public_address(monkeypatch):
    from src.security.url_policy import OutboundURLPolicy

    config = ConfigManager()
    config.set("crawler.security.allow_private_networks", False)
    policy = OutboundURLPolicy(config)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )

    assert policy.validate("https://example.com/image.jpg") == "https://example.com/image.jpg"


def test_create_app_rejects_insecure_remote_configuration(tmp_path):
    from main import create_app

    config_path = tmp_path / "insecure.yaml"
    config_path.write_text(
        "\n".join(
            [
                "secrets:",
                f"  api_keys_path: {(tmp_path / 'keys.yaml').as_posix()}",
                "server:",
                "  host: 0.0.0.0",
                "  allow_origins:",
                "    - http://127.0.0.1:5173",
                "  auth:",
                "    enabled: false",
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="authentication"):
        create_app(str(config_path))


def test_api_router_enforces_configured_credentials(tmp_path):
    from main import create_app

    static_dir = tmp_path / "missing"
    config_path = tmp_path / "secure.yaml"
    config_path.write_text(
        "\n".join(
            [
                "secrets:",
                f"  api_keys_path: {(tmp_path / 'keys.yaml').as_posix()}",
                "database:",
                "  db_type: sqlite",
                f"  sqlite_path: {(tmp_path / 'test.db').as_posix()}",
                "server:",
                "  host: 127.0.0.1",
                "  allow_origins:",
                "    - http://127.0.0.1:5173",
                "  openapi:",
                "    title: Test API",
                "    description: Test training preparation API",
                "    version: 1.0.0",
                f"  static_dir: {static_dir.as_posix()}",
                "  auth:",
                "    enabled: true",
                "    api_key: read-key",
                "    admin_api_key: admin-key",
                "storage:",
                f"  model_dir: {(tmp_path / 'models').as_posix()}",
                "  cleanup:",
                "    enabled: false",
            ]
        ),
        encoding="utf-8",
    )

    app = create_app(str(config_path))
    client = TestClient(app)

    assert client.get("/api/config/system-status").status_code == 401
    assert client.get(
        "/api/config/system-status",
        headers={"Authorization": "Bearer read-key"},
    ).status_code == 200
    assert client.get(
        "/api/config/api-settings",
        headers={"Authorization": "Bearer read-key"},
    ).status_code == 403
    assert client.get(
        "/api/config/api-settings",
        headers={"Authorization": "Bearer admin-key"},
    ).status_code == 200

    schema = client.get(
        "/openapi.json",
        headers={"Authorization": "Bearer read-key"},
    ).json()
    assert "HTTPBearer" in schema["components"]["securitySchemes"]
    assert "APIKeyHeader" in schema["components"]["securitySchemes"]


def test_internal_errors_do_not_leak_exception_details(tmp_path):
    from fastapi import FastAPI
    from main import install_exception_handlers

    app = FastAPI()
    install_exception_handlers(app)

    @app.get("/explode")
    async def explode():
        raise RuntimeError("database password leaked")

    response = TestClient(app, raise_server_exceptions=False).get("/explode")

    assert response.status_code == 500
    assert response.json()["detail"] == "Internal server error."
    assert "password" not in response.text


def test_video_path_policy_only_allows_configured_media_roots(tmp_path):
    from src.api.routes.video import resolve_video_path

    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    raw_dir.mkdir()
    processed_dir.mkdir()
    allowed_video = raw_dir / "allowed.mp4"
    allowed_video.write_bytes(b"video")
    outside_video = tmp_path / "outside.mp4"
    outside_video.write_bytes(b"video")

    config = ConfigManager()
    config.set("storage.raw_data_dir", str(raw_dir))
    config.set("storage.processed_data_dir", str(processed_dir))
    config.set("storage.upload.allowed_video_extensions", [".mp4"])

    assert resolve_video_path(config, str(allowed_video)) == str(allowed_video.resolve())
    with pytest.raises(HTTPException) as exc:
        resolve_video_path(config, str(outside_video))
    assert exc.value.status_code == 403


def test_safe_http_client_validates_redirect_targets(monkeypatch):
    from src.security.http_client import SafeHttpClient

    class RedirectResponse:
        status_code = 302
        headers = {"Location": "http://127.0.0.1/internal"}

        def close(self):
            return None

    config = ConfigManager()
    config.set("crawler.security.allow_private_networks", False)
    config.set("crawler.security.allowed_ports", [80, 443])
    config.set("crawler.security.max_redirects", 2)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )
    monkeypatch.setattr("requests.get", lambda *_args, **_kwargs: RedirectResponse())

    with pytest.raises(ValueError, match="private"):
        SafeHttpClient(config).get("https://example.com/start")


def test_safe_http_client_strips_credentials_on_unapproved_redirect_domain(monkeypatch):
    from src.security.http_client import SafeHttpClient

    calls = []

    class Response:
        def __init__(self, status_code, headers):
            self.status_code = status_code
            self.headers = headers

        def close(self):
            return None

    responses = iter([
        Response(302, {"Location": "https://untrusted.example.net/final"}),
        Response(200, {}),
    ])

    def fake_get(url, **kwargs):
        calls.append((url, dict(kwargs.get("headers") or {})))
        return next(responses)

    config = ConfigManager()
    config.set("crawler.security.allow_private_networks", False)
    config.set("crawler.security.allowed_ports", [80, 443])
    config.set("crawler.security.max_redirects", 2)
    config.set("crawler.request_credential_allowed_domains", ["example.com"])
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ],
    )
    monkeypatch.setattr("requests.get", fake_get)

    SafeHttpClient(config).get(
        "https://example.com/start",
        headers={
            "Authorization": "Bearer secret-token",
            "Cookie": "session=secret-cookie",
            "Accept": "text/html",
        },
    )

    assert calls[0][1]["Authorization"] == "Bearer secret-token"
    assert calls[0][1]["Cookie"] == "session=secret-cookie"
    assert "Authorization" not in calls[1][1]
    assert "Cookie" not in calls[1][1]
    assert calls[1][1]["Accept"] == "text/html"


def test_limited_response_iterator_rejects_oversized_body():
    from src.security.http_client import iter_content_limited

    class Response:
        headers = {}

        def iter_content(self, chunk_size):
            yield b"1234"
            yield b"5678"

        def close(self):
            self.closed = True

    response = Response()
    with pytest.raises(ValueError, match="size"):
        list(iter_content_limited(response, chunk_size=4, max_bytes=6))
    assert response.closed is True

import hmac
import ipaddress
from typing import Optional

from fastapi import Depends, HTTPException, Security, WebSocket, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from starlette.requests import HTTPConnection

from src.api.dependencies import get_config
from src.config.config_manager import ConfigManager


_bearer = HTTPBearer(auto_error=False)
_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def _is_loopback_bind(host: Optional[str]) -> bool:
    if not host:
        return True
    normalized = str(host).strip().lower()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _configured_key(config: ConfigManager, key_path: str) -> str:
    value = config.get(key_path)
    if not value or str(value).startswith("YOUR_"):
        return ""
    return str(value)


def validate_security_configuration(config: ConfigManager) -> None:
    host = config.get("server.host")
    if _is_loopback_bind(host):
        return

    if not config.get("server.auth.enabled"):
        raise ValueError("Non-loopback server binding requires authentication.")

    if not _configured_key(config, "server.auth.api_key"):
        raise ValueError("Non-loopback server binding requires server.auth.api_key.")

    if not _configured_key(config, "server.auth.admin_api_key"):
        raise ValueError("Non-loopback server binding requires server.auth.admin_api_key.")

    origins = config.get("server.allow_origins") or []
    if "*" in origins:
        raise ValueError("Non-loopback server binding cannot use wildcard CORS.")


def _extract_token(
    request: HTTPConnection,
    bearer: Optional[HTTPAuthorizationCredentials] = None,
    api_key: Optional[str] = None,
) -> str:
    if bearer and bearer.scheme.lower() == "bearer":
        return bearer.credentials
    if api_key:
        return api_key

    authorization = request.headers.get("Authorization", "")
    scheme, _, credentials = authorization.partition(" ")
    if scheme.lower() == "bearer" and credentials:
        return credentials.strip()
    for protocol in request.headers.get("Sec-WebSocket-Protocol", "").split(","):
        protocol = protocol.strip()
        if protocol.startswith("bearer."):
            return protocol.removeprefix("bearer.")
    return request.headers.get("X-API-Key", "").strip()


def authorize_request(
    request: HTTPConnection,
    config: ConfigManager,
    *,
    admin: bool = False,
    bearer: Optional[HTTPAuthorizationCredentials] = None,
    api_key: Optional[str] = None,
) -> str:
    if not config.get("server.auth.enabled"):
        return "local"

    token = _extract_token(request, bearer=bearer, api_key=api_key)
    admin_key = _configured_key(config, "server.auth.admin_api_key")
    read_key = _configured_key(config, "server.auth.api_key")

    if admin_key and token and hmac.compare_digest(token, admin_key):
        return "admin"
    if not admin and read_key and token and hmac.compare_digest(token, read_key):
        return "reader"

    if token:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The supplied API credential does not grant access to this operation.",
        )
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="API authentication is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def require_api_access(
    request: HTTPConnection,
    config: ConfigManager = Depends(get_config),
    bearer: Optional[HTTPAuthorizationCredentials] = Security(_bearer),
    api_key: Optional[str] = Security(_api_key_header),
) -> str:
    return authorize_request(
        request,
        config,
        bearer=bearer,
        api_key=api_key,
    )


def require_admin_access(
    request: HTTPConnection,
    config: ConfigManager = Depends(get_config),
    bearer: Optional[HTTPAuthorizationCredentials] = Security(_bearer),
    api_key: Optional[str] = Security(_api_key_header),
) -> str:
    return authorize_request(
        request,
        config,
        admin=True,
        bearer=bearer,
        api_key=api_key,
    )


def authorize_websocket(websocket: WebSocket, config: ConfigManager) -> Optional[str]:
    if not config.get("server.auth.enabled"):
        return None

    token = websocket.headers.get("X-API-Key", "")
    authorization = websocket.headers.get("Authorization", "")
    scheme, _, credentials = authorization.partition(" ")
    if scheme.lower() == "bearer" and credentials:
        token = credentials.strip()

    requested_protocol = None
    for protocol in websocket.headers.get("Sec-WebSocket-Protocol", "").split(","):
        protocol = protocol.strip()
        if protocol.startswith("bearer."):
            requested_protocol = protocol
            token = protocol.removeprefix("bearer.")
            break

    read_key = _configured_key(config, "server.auth.api_key")
    admin_key = _configured_key(config, "server.auth.admin_api_key")
    if token and (
        (read_key and hmac.compare_digest(token, read_key))
        or (admin_key and hmac.compare_digest(token, admin_key))
    ):
        return requested_protocol
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="WebSocket authentication is required.",
    )

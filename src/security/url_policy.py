import ipaddress
import socket
from urllib.parse import urlparse

from src.config.config_manager import ConfigManager


class OutboundURLPolicy:
    _ALLOWED_SCHEMES = {"http", "https"}

    def __init__(self, config: ConfigManager):
        self._allow_private = bool(config.get("crawler.security.allow_private_networks"))
        self._allowed_ports = {
            int(port) for port in (config.get("crawler.security.allowed_ports") or [80, 443])
        }

    def validate(self, url: str) -> str:
        parsed = urlparse(str(url))
        if parsed.scheme.lower() not in self._ALLOWED_SCHEMES:
            raise ValueError("Only HTTP and HTTPS crawler URLs are allowed.")
        if not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Crawler URL must contain a hostname and no embedded credentials.")

        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        if port not in self._allowed_ports:
            raise ValueError("Crawler URL uses a disallowed network port.")

        for address in self._resolve_addresses(parsed.hostname, port):
            if not self._allow_private and self._is_non_public(address):
                raise ValueError("Crawler URL resolves to a private or non-public network address.")
        return url

    @staticmethod
    def _resolve_addresses(hostname: str, port: int) -> set[str]:
        try:
            literal = ipaddress.ip_address(hostname)
            return {str(literal)}
        except ValueError:
            pass

        try:
            return {
                item[4][0]
                for item in socket.getaddrinfo(
                    hostname,
                    port,
                    type=socket.SOCK_STREAM,
                )
            }
        except socket.gaierror as exc:
            raise ValueError("Crawler hostname could not be resolved.") from exc

    @staticmethod
    def _is_non_public(address: str) -> bool:
        ip = ipaddress.ip_address(address)
        return not ip.is_global

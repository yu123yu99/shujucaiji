import base64
import binascii
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote_to_bytes


_MIME_EXTENSIONS = {
    "image/bmp": ".bmp",
    "image/gif": ".gif",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


@dataclass(frozen=True)
class EmbeddedImageSaveResult:
    path: str = ""
    source_url: str = ""
    reason_code: str | None = None


def _decode_data_image(data_url: str) -> tuple[str, bytes] | None:
    if not isinstance(data_url, str) or not data_url.startswith("data:image/"):
        return None
    header, separator, payload = data_url.partition(",")
    if not separator:
        return None
    media_type = header[5:].split(";", 1)[0].strip().lower()
    if media_type not in _MIME_EXTENSIONS:
        return None
    try:
        if ";base64" in header.lower():
            decoded = base64.b64decode(payload, validate=True)
        else:
            decoded = unquote_to_bytes(payload)
    except (ValueError, binascii.Error):
        return None
    return media_type, decoded


class EmbeddedImageStore:
    def __init__(self, config, *, quality_checker):
        self.config = config
        self.quality_checker = quality_checker

    def save(
        self,
        data_url: str,
        save_dir: str,
        *,
        source_page_url: str,
    ) -> EmbeddedImageSaveResult:
        decoded = _decode_data_image(data_url)
        if decoded is None:
            return EmbeddedImageSaveResult(reason_code="format_unavailable")
        media_type, content = decoded
        max_bytes = int(
            self.config.get("crawler.browser_fallback.max_embedded_image_bytes")
        )
        if not content or len(content) > max_bytes:
            return EmbeddedImageSaveResult(reason_code="size_limit")

        digest = hashlib.sha256(content).hexdigest()
        extension = _MIME_EXTENSIONS[media_type]
        target_dir = Path(save_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        target_path = target_dir / f"embedded_{digest[:24]}{extension}"
        source_url = f"embedded://browser/{digest}"
        if target_path.exists():
            return EmbeddedImageSaveResult(
                path=str(target_path),
                source_url=source_url,
            )

        temporary_path = target_path.with_suffix(f"{extension}.part")
        try:
            temporary_path.write_bytes(content)
            os.replace(temporary_path, target_path)
            if not self.quality_checker(str(target_path)):
                target_path.unlink(missing_ok=True)
                return EmbeddedImageSaveResult(reason_code="quality_filtered")
        except OSError:
            temporary_path.unlink(missing_ok=True)
            target_path.unlink(missing_ok=True)
            return EmbeddedImageSaveResult(reason_code="unknown_error")

        return EmbeddedImageSaveResult(
            path=str(target_path),
            source_url=source_url,
        )

import hashlib
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from src.crawler.credential_profiles import domain_matches, normalize_domain
from src.crawler.request_credentials import scoped_cookie_objects, scoped_request_headers
from src.crawler.url_redaction import redact_url_for_logs as _redact_url
from src.security.url_policy import OutboundURLPolicy


def _positive_int(value) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


@dataclass(frozen=True)
class ResolverOptions:
    mode: str = "auto"
    quality: str = "balanced"
    max_height: int = 1080
    allow_separate_av: bool = True


@dataclass(frozen=True)
class ResolvedMediaStream:
    url: str
    format_id: str
    protocol: str
    extension: str
    headers: dict[str, str] = field(default_factory=dict)
    filesize: int | None = None
    height: int | None = None
    vcodec: str | None = None
    acodec: str | None = None


@dataclass(frozen=True)
class VideoAcquisitionPlan:
    kind: str
    provider: str
    source_url: str
    video: ResolvedMediaStream
    audio: ResolvedMediaStream | None = None
    estimated_bytes: int | None = None

    def diagnostics(self) -> dict[str, Any]:
        return {
            "resolver_provider": self.provider,
            "resolver_protocol": self.video.protocol,
            "resolver_format": self.video.format_id,
            "plan_kind": self.kind,
            "estimated_bytes": self.estimated_bytes,
            "video_url": _redact_url(self.video.url),
            "audio_url": _redact_url(self.audio.url) if self.audio else None,
        }


@dataclass(frozen=True)
class VideoResolutionResult:
    plan: VideoAcquisitionPlan | None
    reason_code: str | None
    diagnostics: dict[str, Any]


@dataclass(frozen=True)
class VideoAcquisitionExecutionResult:
    path: str = ""
    ffmpeg_used: bool = False
    error: str | None = None
    retained_parts: bool = False


class FFmpegMerger:
    def __init__(self, config, runner=None):
        self.config = config
        self._runner = runner or subprocess.run

    def _executable(self) -> str:
        configured = str(
            self.config.get("crawler.ffmpeg.executable_path", "") or ""
        ).strip()
        if configured:
            return configured
        try:
            import imageio_ffmpeg

            return imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            return ""

    def merge(self, video_path: str, audio_path: str, output_path: str):
        executable = self._executable()
        if not executable or not os.path.isfile(executable):
            return False, "ffmpeg_unavailable"
        command = [
            executable,
            "-nostdin",
            "-y",
            "-i",
            video_path,
            "-i",
            audio_path,
            "-c",
            "copy",
            output_path,
        ]
        startupinfo = None
        if os.name == "nt":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        try:
            completed = self._runner(
                command,
                capture_output=True,
                check=False,
                timeout=float(
                    self.config.get("crawler.ffmpeg.merge_timeout_seconds", 300)
                ),
                startupinfo=startupinfo,
            )
        except subprocess.TimeoutExpired:
            return False, "ffmpeg merge timed out"
        if completed.returncode != 0:
            return False, "ffmpeg merge failed"
        if not os.path.isfile(output_path) or os.path.getsize(output_path) <= 0:
            return False, "ffmpeg produced no output"
        return True, None


class VideoAcquisitionExecutor:
    def __init__(
        self,
        config,
        *,
        url_policy=None,
        stream_downloader=None,
        merger=None,
    ):
        self.config = config
        self.url_policy = url_policy or OutboundURLPolicy(config)
        self.stream_downloader = stream_downloader
        self.merger = merger or FFmpegMerger(config)

    def _task_paths(self, plan: VideoAcquisitionPlan, save_dir: str):
        root = Path(save_dir) / str(
            self.config.get(
                "crawler.external_resolver.temp_subdir",
                "resolver_parts",
            )
        )
        task_id = hashlib.sha256(plan.source_url.encode("utf-8")).hexdigest()[:16]
        task_dir = root / task_id
        task_dir.mkdir(parents=True, exist_ok=True)
        extension = str(
            self.config.get(
                "crawler.external_resolver.output_extension",
                ".mp4",
            )
        )
        if not extension.startswith("."):
            extension = f".{extension}"
        prefix = str(
            self.config.get(
                "crawler.external_resolver.output_prefix",
                "resolved_",
            )
        )
        return root, task_dir, Path(save_dir) / f"{prefix}{task_id}{extension}"

    @staticmethod
    def _cleanup_empty_root(root: Path) -> None:
        try:
            root.rmdir()
        except OSError:
            pass

    def execute(
        self,
        plan: VideoAcquisitionPlan,
        save_dir: str,
    ) -> VideoAcquisitionExecutionResult:
        if self.stream_downloader is None:
            return VideoAcquisitionExecutionResult(error="stream downloader unavailable")
        self.url_policy.validate(plan.video.url)
        if plan.audio:
            self.url_policy.validate(plan.audio.url)

        root, task_dir, output_path = self._task_paths(plan, save_dir)
        if plan.kind != "separate_av":
            path = self.stream_downloader(plan.video, task_dir, plan.source_url)
            if not path:
                return VideoAcquisitionExecutionResult(error="media download failed")
            final_path = Path(save_dir) / Path(path).name
            if Path(path) != final_path:
                shutil.move(path, final_path)
            shutil.rmtree(task_dir, ignore_errors=True)
            self._cleanup_empty_root(root)
            return VideoAcquisitionExecutionResult(path=str(final_path))

        video_path = self.stream_downloader(plan.video, task_dir, plan.source_url)
        audio_path = self.stream_downloader(plan.audio, task_dir, plan.source_url)
        if not video_path or not audio_path:
            return VideoAcquisitionExecutionResult(
                error="media part download failed",
                retained_parts=True,
            )
        total_part_bytes = os.path.getsize(video_path) + os.path.getsize(audio_path)
        max_video_bytes = int(
            self.config.get("crawler.security.max_video_bytes")
        )
        if total_part_bytes > max_video_bytes:
            return VideoAcquisitionExecutionResult(
                error="size_limit",
                retained_parts=True,
            )
        merged, error = self.merger.merge(
            video_path,
            audio_path,
            str(output_path),
        )
        if not merged:
            if output_path.exists():
                output_path.unlink()
            return VideoAcquisitionExecutionResult(
                ffmpeg_used=True,
                error=error,
                retained_parts=True,
            )
        shutil.rmtree(task_dir, ignore_errors=True)
        self._cleanup_empty_root(root)
        return VideoAcquisitionExecutionResult(
            path=str(output_path),
            ffmpeg_used=True,
        )


class VideoFormatSelector:
    def __init__(self, config):
        self.config = config
        self.max_video_bytes = int(
            config.get("crawler.security.max_video_bytes")
        )
        self.max_candidates = int(
            config.get("crawler.external_resolver.max_format_candidates", 50)
        )

    @staticmethod
    def _stream(format_info: dict[str, Any]) -> ResolvedMediaStream:
        video_extension = str(format_info.get("video_ext") or "none")
        audio_extension = str(format_info.get("audio_ext") or "none")
        video_codec = format_info.get("vcodec")
        audio_codec = format_info.get("acodec")
        if not video_codec and video_extension != "none":
            video_codec = "unknown"
        if not audio_codec and audio_extension != "none":
            audio_codec = "unknown"
        return ResolvedMediaStream(
            url=str(format_info.get("url") or ""),
            format_id=str(format_info.get("format_id") or "unknown"),
            protocol=str(format_info.get("protocol") or "https"),
            extension=str(format_info.get("ext") or "mp4"),
            headers={
                str(key): str(value)
                for key, value in (format_info.get("http_headers") or {}).items()
            },
            filesize=_positive_int(
                format_info.get("filesize") or format_info.get("filesize_approx")
            ),
            height=_positive_int(format_info.get("height")),
            vcodec=str(video_codec or "none"),
            acodec=str(audio_codec or "none"),
        )

    def _eligible(self, formats, options: ResolverOptions) -> list[ResolvedMediaStream]:
        streams = []
        for item in list(formats or [])[: self.max_candidates]:
            if not isinstance(item, dict) or item.get("has_drm"):
                continue
            stream = self._stream(item)
            if not stream.url.startswith(("http://", "https://")):
                continue
            if stream.height and options.max_height and stream.height > options.max_height:
                continue
            if stream.filesize and stream.filesize > self.max_video_bytes:
                continue
            streams.append(stream)
        return streams

    @staticmethod
    def _is_video(stream: ResolvedMediaStream) -> bool:
        return stream.vcodec not in (None, "", "none")

    @staticmethod
    def _is_audio(stream: ResolvedMediaStream) -> bool:
        return stream.acodec not in (None, "", "none")

    @staticmethod
    def _kind(stream: ResolvedMediaStream) -> str:
        protocol = stream.protocol.lower()
        path = _redact_url(stream.url).lower()
        if "m3u8" in protocol or path.endswith(".m3u8"):
            return "hls"
        if "dash" in protocol or path.endswith(".mpd"):
            return "dash"
        return "direct"

    @staticmethod
    def _quality_key(stream: ResolvedMediaStream, quality: str):
        height = stream.height or 0
        size = stream.filesize or 0
        if quality == "compact":
            return (-(size or 2**63), height)
        return (height, size)

    def _best(self, streams, quality: str):
        if not streams:
            return None
        return max(streams, key=lambda stream: self._quality_key(stream, quality))

    def select(
        self,
        source_url: str,
        formats: list[dict[str, Any]],
        options: ResolverOptions,
    ) -> VideoAcquisitionPlan | None:
        streams = self._eligible(formats, options)
        progressive = [
            stream
            for stream in streams
            if self._is_video(stream) and self._is_audio(stream)
        ]
        selected = self._best(progressive, options.quality)
        if selected:
            return VideoAcquisitionPlan(
                kind=self._kind(selected),
                provider="yt_dlp",
                source_url=source_url,
                video=selected,
                estimated_bytes=selected.filesize,
            )

        if not options.allow_separate_av:
            return None
        video = self._best(
            [stream for stream in streams if self._is_video(stream) and not self._is_audio(stream)],
            options.quality,
        )
        audio = self._best(
            [stream for stream in streams if self._is_audio(stream) and not self._is_video(stream)],
            options.quality,
        )
        if not video or not audio:
            return None
        estimated = None
        if video.filesize is not None and audio.filesize is not None:
            estimated = video.filesize + audio.filesize
            if estimated > self.max_video_bytes:
                return None
        return VideoAcquisitionPlan(
            kind="separate_av",
            provider="yt_dlp",
            source_url=source_url,
            video=video,
            audio=audio,
            estimated_bytes=estimated,
        )


class YtDlpVideoResolver:
    def __init__(
        self,
        config,
        extractor: Callable[[str, ResolverOptions], dict[str, Any]] | None = None,
        url_policy=None,
    ):
        self.config = config
        self.selector = VideoFormatSelector(config)
        self.url_policy = url_policy or OutboundURLPolicy(config)
        self._uses_builtin_extractor = extractor is None
        self._extractor = extractor or self._extract
        self._ephemeral_cookies: list[dict[str, Any]] = []

    def inherit_ephemeral_cookies(self, cookies: list[dict] | None) -> None:
        self._ephemeral_cookies = [
            dict(cookie) for cookie in (cookies or [])
            if isinstance(cookie, dict)
            and str(cookie.get("name") or "").strip()
            and "value" in cookie
        ]

    def _ephemeral_cookies_for_url(self, url: str) -> list[dict[str, Any]]:
        target_domain = normalize_domain(urlsplit(url).hostname)
        return [
            cookie
            for cookie in self._ephemeral_cookies
            if domain_matches(
                target_domain,
                normalize_domain(cookie.get("domain") or target_domain),
            )
        ]

    def _build_ydl_options(self, url: str) -> dict[str, Any]:
        ydl_options = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "noplaylist": True,
            "cachedir": False,
            "socket_timeout": float(
                self.config.get(
                    "crawler.external_resolver.socket_timeout_seconds",
                    15,
                )
            ),
        }
        allowed_header_names = {
            str(name).strip().lower()
            for name in self.config.get(
                "crawler.external_resolver.allowed_header_names",
                [],
            )
            if str(name or "").strip()
        }
        headers = {
            str(name): str(value)
            for name, value in scoped_request_headers(self.config, url).items()
            if str(name).lower() in allowed_header_names
        }
        cookies_by_key = {}
        for cookie in [
            *scoped_cookie_objects(self.config, url),
            *self._ephemeral_cookies_for_url(url),
        ]:
            cookies_by_key[
                (
                    str(cookie.get("name") or ""),
                    str(cookie.get("domain") or ""),
                    str(cookie.get("path") or "/"),
                )
            ] = cookie
        cookies = list(cookies_by_key.values())
        if cookies and "cookie" in allowed_header_names:
            headers["Cookie"] = "; ".join(
                f"{cookie['name']}={cookie['value']}" for cookie in cookies
            )
        if headers:
            ydl_options["http_headers"] = headers

        js_runtime = str(
            self.config.get("crawler.external_resolver.js_runtime", "") or ""
        ).strip()
        if js_runtime:
            runtime_options: dict[str, str] = {}
            runtime_path = str(
                self.config.get(
                    "crawler.external_resolver.deno_executable_path",
                    "",
                )
                or ""
            ).strip()
            if not runtime_path:
                environment_variable = str(
                    self.config.get(
                        "crawler.external_resolver.deno_path_environment_variable",
                        "",
                    )
                    or ""
                ).strip()
                if environment_variable:
                    runtime_path = str(
                        os.environ.get(environment_variable, "") or ""
                    ).strip()
            if runtime_path:
                runtime_options["path"] = runtime_path
            ydl_options["js_runtimes"] = {js_runtime: runtime_options}
        return ydl_options

    def _extract(self, url: str, _options: ResolverOptions) -> dict[str, Any]:
        from yt_dlp import YoutubeDL

        ydl_options = self._build_ydl_options(url)
        with YoutubeDL(ydl_options) as ydl:
            return ydl.extract_info(url, download=False)

    @staticmethod
    def _base_diagnostics() -> dict[str, Any]:
        return {
            "resolver_attempted": True,
            "resolver_provider": "yt_dlp",
        }

    def resolve(
        self,
        url: str,
        options: ResolverOptions,
    ) -> VideoResolutionResult:
        diagnostics = self._base_diagnostics()
        if self._uses_builtin_extractor:
            try:
                self.url_policy.validate(url)
            except (OSError, ValueError) as exc:
                diagnostics.update(
                    {
                        "message": "The source URL is blocked by the outbound network policy.",
                        "error_type": exc.__class__.__name__,
                    }
                )
                return VideoResolutionResult(None, "access_denied", diagnostics)
        try:
            info = self._extractor(url, options) or {}
        except Exception as exc:
            message = str(exc)
            reason = (
                "authorized_session_required"
                if any(token in message.lower() for token in ("login", "sign in", "cookies"))
                else "unsupported_site"
            )
            diagnostics["message"] = (
                "An authorized site session is required."
                if reason == "authorized_session_required"
                else "The external resolver could not resolve this page."
            )
            diagnostics["error_type"] = exc.__class__.__name__
            return VideoResolutionResult(None, reason, diagnostics)

        if info.get("is_live") or info.get("live_status") in {"is_live", "is_upcoming"}:
            return VideoResolutionResult(None, "live_stream_unsupported", diagnostics)

        formats = list(info.get("formats") or [])
        if info.get("has_drm") or any(
            isinstance(item, dict) and item.get("has_drm") for item in formats
        ):
            return VideoResolutionResult(None, "drm_protected", diagnostics)

        if not formats and info.get("url"):
            formats = [info]
        plan = self.selector.select(url, formats, options)
        if not plan:
            return VideoResolutionResult(None, "format_unavailable", diagnostics)
        diagnostics.update(plan.diagnostics())
        return VideoResolutionResult(plan, None, diagnostics)

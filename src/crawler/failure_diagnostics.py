from dataclasses import asdict, dataclass

import requests

from src.crawler.url_redaction import redact_text_for_logs, redact_url_for_logs


@dataclass(frozen=True)
class FailureDescriptor:
    label: str
    next_action: str
    priority: int


@dataclass(frozen=True)
class FailureEvent:
    reason_code: str
    stage: str
    message: str
    source_url: str | None = None
    status_code: int | None = None


FAILURE_DESCRIPTORS = {
    "robots_disallowed": FailureDescriptor(
        "robots.txt 禁止采集",
        "停止采集该路径，或联系站点方获得允许后再试。",
        100,
    ),
    "authorization_required": FailureDescriptor(
        "需要授权或登录",
        "确认已获得采集授权，并配置该站点允许使用的会话或凭据。",
        90,
    ),
    "access_denied": FailureDescriptor(
        "服务端拒绝访问",
        "站点返回 403；请确认授权和访问政策，不要尝试绕过风控。",
        85,
    ),
    "redirect_limit": FailureDescriptor(
        "重定向次数超限",
        "检查目标地址是否存在循环跳转，必要时在站点画像中调整重定向上限。",
        80,
    ),
    "size_limit": FailureDescriptor(
        "资源超过大小限制",
        "选择较小资源，或在确认磁盘容量后调整站点画像的文件大小上限。",
        75,
    ),
    "timeout": FailureDescriptor(
        "访问或下载超时",
        "稍后重试，或为该站点调整超时、浏览器模式和候选数量。",
        70,
    ),
    "browser_unavailable": FailureDescriptor(
        "浏览器采集运行时不可用",
        "检查内置浏览器或 Playwright 运行时配置后重试。",
        65,
    ),
    "authorized_session_required": FailureDescriptor(
        "需要已授权会话",
        "请先在会话保险库中配置该站点允许使用的登录会话，再重新采集。",
        89,
    ),
    "drm_protected": FailureDescriptor(
        "媒体受 DRM 保护",
        "平台不会绕过 DRM；请改用站点明确提供下载权限的公开媒体。",
        88,
    ),
    "live_stream_unsupported": FailureDescriptor(
        "暂不支持直播流录制",
        "请选择已结束且可公开下载的点播内容；当前版本只识别直播，不进行录制。",
        78,
    ),
    "ffmpeg_unavailable": FailureDescriptor(
        "视频合并运行时不可用",
        "检查安装包内置 FFmpeg 是否完整，修复运行时后重试该任务。",
        76,
    ),
    "format_unavailable": FailureDescriptor(
        "没有符合条件的视频格式",
        "尝试调整质量档位或最大分辨率；如站点未公开可下载格式，则无法采集。",
        62,
    ),
    "unsupported_site": FailureDescriptor(
        "暂不支持该页面结构",
        "尝试浏览器采集模式或提供公开媒体直链；网站更新后可能需要升级解析组件。",
        55,
    ),
    "quality_filtered": FailureDescriptor(
        "媒体被质量策略过滤",
        "检查尺寸、宽高比、清晰度和信息熵策略，必要时选择合适的质量模式。",
        60,
    ),
    "no_media": FailureDescriptor(
        "页面未暴露可下载媒体",
        "运行站点预检，并检查动态渲染、frame、DOM 选择器或公开媒体地址。",
        10,
    ),
    "unknown_error": FailureDescriptor(
        "采集过程发生未知错误",
        "查看失败事件和原始错误信息，确认站点状态与本地网络后重试。",
        1,
    ),
}


def refine_crawl_outcome(
    *,
    status: str,
    stage: str,
    message: str,
    failure_diagnostics: dict,
) -> dict:
    reason_code = failure_diagnostics.get("reason_code")
    if status == "success" or reason_code in (None, "no_media"):
        return {"status": status, "stage": stage, "message": message}

    if reason_code == "quality_filtered":
        refined_status = "empty"
    elif reason_code == "robots_disallowed":
        refined_status = "blocked"
    else:
        refined_status = "error"
    return {
        "status": refined_status,
        "stage": failure_diagnostics.get("reason_stage") or stage,
        "message": (
            failure_diagnostics.get("reason_message")
            or failure_diagnostics.get("reason_label")
            or message
        ),
    }


def _reason_from_message(message: str) -> str:
    normalized = str(message or "").lower()
    if "drm" in normalized and any(
        token in normalized for token in ("protect", "encrypted", "protected")
    ):
        return "drm_protected"
    if any(token in normalized for token in ("live stream", "livestream", "is live")):
        return "live_stream_unsupported"
    if "format" in normalized and any(
        token in normalized for token in ("not available", "unavailable", "no suitable")
    ):
        return "format_unavailable"
    if "ffmpeg" in normalized and any(
        token in normalized for token in ("not found", "unavailable", "missing")
    ):
        return "ffmpeg_unavailable"
    if any(token in normalized for token in ("sign in", "login", "log in")) and any(
        token in normalized for token in ("cookie", "session", "confirm access", "required")
    ):
        return "authorized_session_required"
    if "extractor" in normalized and any(
        token in normalized for token in ("unsupported", "supports this url", "no suitable")
    ):
        return "unsupported_site"
    if "robots" in normalized and any(
        token in normalized for token in ("disallow", "forbid", "禁止")
    ):
        return "robots_disallowed"
    if "redirect" in normalized and any(
        token in normalized for token in ("limit", "loop", "exceed")
    ):
        return "redirect_limit"
    if "size limit" in normalized or "too large" in normalized:
        return "size_limit"
    if "timeout" in normalized or "timed out" in normalized:
        return "timeout"
    if "401" in normalized or "authorization" in normalized:
        return "authorization_required"
    if "403" in normalized or "access denied" in normalized:
        return "access_denied"
    if "quality" in normalized or "质量" in normalized:
        return "quality_filtered"
    if "playwright" in normalized and any(
        token in normalized for token in ("not installed", "unavailable", "not found")
    ):
        return "browser_unavailable"
    return "unknown_error"


class CrawlFailureTracker:
    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self._events: list[FailureEvent] = []
        self.quality_filtered_count = 0

    def record(
        self,
        reason_code: str,
        *,
        stage: str,
        message: str,
        source_url: str | None = None,
        status_code: int | None = None,
    ) -> None:
        code = reason_code if reason_code in FAILURE_DESCRIPTORS else "unknown_error"
        self._events.append(
            FailureEvent(
                reason_code=code,
                stage=stage,
                message=redact_text_for_logs(message),
                source_url=redact_url_for_logs(source_url),
                status_code=status_code,
            )
        )

    def record_http_status(
        self,
        status_code: int,
        *,
        stage: str,
        source_url: str | None = None,
    ) -> None:
        if status_code == 401:
            code = "authorization_required"
        elif status_code == 403:
            code = "access_denied"
        else:
            code = "unknown_error"
        self.record(
            code,
            stage=stage,
            message=f"HTTP {status_code}",
            source_url=source_url,
            status_code=status_code,
        )

    def record_exception(
        self,
        exception: Exception,
        *,
        stage: str,
        source_url: str | None = None,
    ) -> None:
        if isinstance(exception, requests.Timeout):
            code = "timeout"
        elif exception.__class__.__name__ == "BrowserRendererUnavailable":
            code = "browser_unavailable"
        else:
            code = _reason_from_message(str(exception))
        self.record(
            code,
            stage=stage,
            message=str(exception),
            source_url=source_url,
        )

    def record_message(
        self,
        message: str,
        *,
        stage: str,
        source_url: str | None = None,
    ) -> None:
        self.record(
            _reason_from_message(message),
            stage=stage,
            message=message,
            source_url=source_url,
        )

    def record_quality_filtered(self, source_url: str | None = None) -> None:
        self.quality_filtered_count += 1
        self.record(
            "quality_filtered",
            stage="quality_filter",
            message="Media asset was rejected by the configured quality filter.",
            source_url=source_url,
        )

    def build(self, *, status: str) -> dict:
        events = [asdict(event) for event in self._events]
        if status == "success":
            return {
                "reason_code": None,
                "reason_label": None,
                "next_action": None,
                "failure_events": events,
                "quality_filtered_count": self.quality_filtered_count,
                "reason_stage": None,
                "reason_message": None,
            }

        if self._events:
            selected = max(
                self._events,
                key=lambda event: FAILURE_DESCRIPTORS[event.reason_code].priority,
            )
            reason_code = selected.reason_code
        else:
            selected = None
            reason_code = "no_media" if status == "empty" else "unknown_error"
        descriptor = FAILURE_DESCRIPTORS[reason_code]
        return {
            "reason_code": reason_code,
            "reason_label": descriptor.label,
            "next_action": descriptor.next_action,
            "failure_events": events,
            "quality_filtered_count": self.quality_filtered_count,
            "reason_stage": selected.stage if selected else None,
            "reason_message": selected.message if selected else None,
        }

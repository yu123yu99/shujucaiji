import hashlib
import os
import shutil
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from urllib.parse import urljoin

from src.config.config_manager import ConfigManager
from src.crawler.media_request_context import apply_media_referer
from src.crawler.request_credentials import apply_request_credentials
from src.crawler.url_redaction import redact_text_for_logs
from src.security.http_client import (
    SafeHttpClient,
    close_response,
    iter_content_limited,
    read_text_limited,
)


@dataclass
class DASHSegmentPlan:
    urls: list[str]
    output_extension: str


class DASHDownloader:
    """
    Conservative DASH MPD downloader for unencrypted static VOD manifests.

    The crawler uses this only for basic SegmentTemplate manifests. Complex live,
    DRM-protected, or multi-period manifests fail explicitly through last_error
    instead of pretending that a playable video was produced.
    """

    def __init__(
        self,
        config_manager: ConfigManager,
        source_page_url: str | None = None,
    ):
        self.config = config_manager
        self.source_page_url = source_page_url
        self.max_workers = int(self.config.get("crawler.dash.max_workers", 4))
        self.segment_timeout = float(
            self.config.get("crawler.dash.segment_timeout_seconds", 10.0)
        )
        self.output_extension = str(
            self.config.get("crawler.dash.output_extension", ".mp4")
        )
        if not self.output_extension.startswith("."):
            self.output_extension = f".{self.output_extension}"
        self.headers = self.config.get("crawler.headers", {})
        self.timeout = self.config.get("crawler.timeout_seconds", 15)
        self.max_retries = int(self.config.get("crawler.max_retries", 3))
        self.retry_delay = float(self.config.get("crawler.delay_seconds", 1.0))
        self.ua_pool = self.config.get("crawler.ua_pool", [])
        self.proxies = self.config.get("crawler.proxies", [])
        self.http_client = SafeHttpClient(self.config)
        self.max_manifest_bytes = int(self.config.get("crawler.security.max_html_bytes"))
        self.max_video_bytes = int(self.config.get("crawler.security.max_video_bytes"))
        self.last_error = ""

    def download(self, mpd_url: str, save_dir: str) -> str:
        self.last_error = ""
        os.makedirs(save_dir, exist_ok=True)

        plan = self._parse_mpd(mpd_url)
        if not plan.urls:
            if not self.last_error:
                self.last_error = "No downloadable DASH segments were found."
            return ""

        url_hash = hashlib.md5(mpd_url.encode("utf-8")).hexdigest()
        temp_dir = os.path.join(save_dir, f"temp_dash_{url_hash}")
        os.makedirs(temp_dir, exist_ok=True)
        target_path = os.path.join(save_dir, f"vid_{url_hash}{plan.output_extension}")

        is_completed = False
        try:
            if not self._download_segments_concurrently(plan.urls, temp_dir):
                self.last_error = self.last_error or "One or more DASH segments failed."
                return ""
            if not self._merge_segments(temp_dir, len(plan.urls), target_path):
                self.last_error = self.last_error or "Failed to merge DASH segments."
                return ""
            if os.path.exists(target_path) and os.path.getsize(target_path) > 0:
                is_completed = True
                return target_path
            self.last_error = "Merged DASH output is empty."
            return ""
        finally:
            if is_completed and os.path.exists(temp_dir):
                shutil.rmtree(temp_dir)

    def _parse_mpd(self, mpd_url: str) -> DASHSegmentPlan:
        manifest = self._fetch_manifest(mpd_url)
        if not manifest:
            return DASHSegmentPlan([], self.output_extension)

        try:
            root = ET.fromstring(manifest)
        except ET.ParseError as exc:
            self.last_error = f"Invalid DASH MPD XML: {redact_text_for_logs(exc)}"
            return DASHSegmentPlan([], self.output_extension)

        if root.get("type", "static").lower() == "dynamic":
            self.last_error = "Live DASH manifests are not supported by the crawler."
            return DASHSegmentPlan([], self.output_extension)
        if self._find_child(root, "ContentProtection") is not None:
            self.last_error = "DRM-protected DASH manifests are not supported."
            return DASHSegmentPlan([], self.output_extension)

        representation = self._select_video_representation(root)
        if not representation:
            self.last_error = "No video Representation was found in DASH manifest."
            return DASHSegmentPlan([], self.output_extension)

        period, adaptation, rep = representation
        template = self._find_direct_child(rep, "SegmentTemplate") or self._find_direct_child(
            adaptation,
            "SegmentTemplate",
        )
        if template is None:
            self.last_error = "Only SegmentTemplate DASH manifests are supported."
            return DASHSegmentPlan([], self.output_extension)

        media_template = template.get("media")
        if not media_template:
            self.last_error = "DASH SegmentTemplate has no media pattern."
            return DASHSegmentPlan([], self.output_extension)

        segment_numbers = self._segment_numbers(template)
        if not segment_numbers:
            self.last_error = "DASH SegmentTemplate has no finite SegmentTimeline."
            return DASHSegmentPlan([], self.output_extension)

        base_url = self._combined_base_url(mpd_url, root, period, adaptation, rep)
        bandwidth = rep.get("bandwidth", "")
        representation_id = rep.get("id", "")
        urls = []
        initialization = template.get("initialization")
        if initialization:
            urls.append(
                urljoin(
                    base_url,
                    self._expand_template(
                        initialization,
                        representation_id=representation_id,
                        bandwidth=bandwidth,
                    ),
                )
            )
        urls.extend(
            urljoin(
                base_url,
                self._expand_template(
                    media_template,
                    representation_id=representation_id,
                    bandwidth=bandwidth,
                    number=number,
                ),
            )
            for number in segment_numbers
        )
        return DASHSegmentPlan(urls, self.output_extension)

    def _fetch_manifest(self, url: str) -> str:
        try:
            response = self.http_client.get(
                url,
                headers=self._get_headers(url),
                proxies=self._get_proxy(),
                timeout=self.timeout,
                stream=True,
            )
            if response.status_code != 200:
                close_response(response)
                self.last_error = f"DASH MPD request returned HTTP {response.status_code}."
                return ""
            manifest = read_text_limited(
                response,
                chunk_size=int(self.config.get("crawler.download_chunk_size", 8192)),
                max_bytes=self.max_manifest_bytes,
            )
            close_response(response)
            return manifest
        except Exception as exc:
            self.last_error = f"Failed to fetch DASH MPD: {redact_text_for_logs(exc)}"
            return ""

    def _download_segment(self, segment_url: str, index: int, temp_dir: str) -> bool:
        dest_path = os.path.join(temp_dir, f"part_{index:05d}.m4s")
        if os.path.exists(dest_path) and os.path.getsize(dest_path) > 0:
            return True

        for attempt in range(self.max_retries):
            try:
                response = self.http_client.get(
                    segment_url,
                    headers=self._get_headers(segment_url),
                    proxies=self._get_proxy(),
                    timeout=self.segment_timeout,
                    stream=True,
                )
                if response.status_code == 200:
                    with open(dest_path, "wb") as target:
                        for chunk in iter_content_limited(
                            response,
                            chunk_size=int(
                                self.config.get("crawler.download_chunk_size", 8192)
                            ),
                            max_bytes=self.max_video_bytes,
                        ):
                            if chunk:
                                target.write(chunk)
                    close_response(response)
                    return True
                close_response(response)
            except Exception as exc:
                self.last_error = (
                    "Failed to download DASH segment: "
                    f"{redact_text_for_logs(exc)}"
                )
            if attempt < self.max_retries - 1:
                time.sleep(self.retry_delay * (2.0**attempt))
        return False

    def _download_segments_concurrently(self, urls: list[str], temp_dir: str) -> bool:
        success_flags = [False] * len(urls)
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_index = {
                executor.submit(self._download_segment, url, index, temp_dir): index
                for index, url in enumerate(urls)
            }
            for future in as_completed(future_to_index):
                index = future_to_index[future]
                try:
                    success_flags[index] = bool(future.result())
                except Exception as exc:
                    self.last_error = (
                        "DASH segment worker failed: "
                        f"{redact_text_for_logs(exc)}"
                    )
                    success_flags[index] = False
        return all(success_flags)

    def _merge_segments(self, temp_dir: str, total_segments: int, target_path: str) -> bool:
        try:
            with open(target_path, "wb") as target:
                for index in range(total_segments):
                    part_path = os.path.join(temp_dir, f"part_{index:05d}.m4s")
                    if not os.path.exists(part_path):
                        return False
                    with open(part_path, "rb") as part:
                        target.write(part.read())
            return True
        except Exception as exc:
            self.last_error = (
                f"Failed to merge DASH output: {redact_text_for_logs(exc)}"
            )
            return False

    def _select_video_representation(self, root):
        candidates = []
        for period in self._children(root, "Period"):
            for adaptation in self._children(period, "AdaptationSet"):
                adaptation_type = " ".join(
                    str(value or "").lower()
                    for value in (
                        adaptation.get("mimeType"),
                        adaptation.get("contentType"),
                        adaptation.get("codecs"),
                    )
                )
                for rep in self._children(adaptation, "Representation"):
                    rep_type = " ".join(
                        str(value or "").lower()
                        for value in (
                            rep.get("mimeType"),
                            rep.get("contentType"),
                            rep.get("codecs"),
                        )
                    )
                    if "audio" in f"{adaptation_type} {rep_type}":
                        continue
                    if "video" not in f"{adaptation_type} {rep_type}" and candidates:
                        continue
                    try:
                        bandwidth = int(rep.get("bandwidth", "0"))
                    except ValueError:
                        bandwidth = 0
                    candidates.append((bandwidth, period, adaptation, rep))
        if not candidates:
            return None
        _, period, adaptation, rep = sorted(candidates, key=lambda item: item[0])[-1]
        return period, adaptation, rep

    def _segment_numbers(self, template) -> list[int]:
        start_number = int(template.get("startNumber", "1"))
        timeline = self._find_direct_child(template, "SegmentTimeline")
        if timeline is None:
            return []
        numbers = []
        next_number = start_number
        for segment in self._children(timeline, "S"):
            repeat = int(segment.get("r", "0"))
            if repeat < 0:
                return []
            count = repeat + 1
            for _ in range(count):
                numbers.append(next_number)
                next_number += 1
        return numbers

    def _combined_base_url(self, manifest_url: str, *elements) -> str:
        base_url = manifest_url
        for element in elements:
            base_child = self._find_direct_child(element, "BaseURL")
            if base_child is not None and base_child.text:
                base_url = urljoin(base_url, base_child.text.strip())
        return base_url

    def _expand_template(
        self,
        value: str,
        *,
        representation_id: str,
        bandwidth: str,
        number: int | None = None,
    ) -> str:
        expanded = value.replace("$RepresentationID$", representation_id)
        expanded = expanded.replace("$Bandwidth$", str(bandwidth))
        if number is not None:
            expanded = self._replace_number_token(expanded, number)
        return expanded

    def _replace_number_token(self, value: str, number: int) -> str:
        import re

        def replace(match):
            width = match.group(1)
            if width:
                return str(number).zfill(int(width))
            return str(number)

        return re.sub(r"\$Number(?:%0(\d+)d)?\$", replace, value)

    def _get_headers(self, url: str | None = None) -> dict:
        import random

        headers = dict(self.headers)
        if self.ua_pool:
            headers["User-Agent"] = random.choice(self.ua_pool)
        if url:
            apply_request_credentials(self.config, url, headers)
            apply_media_referer(
                self.config,
                headers,
                self.source_page_url,
                url,
            )
        return headers

    def _get_proxy(self) -> dict | None:
        import random

        if not self.proxies:
            return None
        proxy = random.choice(self.proxies)
        return {"http": proxy, "https": proxy}

    def _find_child(self, element, name: str):
        for child in element.iter():
            if self._local_name(child.tag) == name:
                return child
        return None

    def _find_direct_child(self, element, name: str):
        for child in list(element):
            if self._local_name(child.tag) == name:
                return child
        return None

    def _children(self, element, name: str):
        return [child for child in list(element) if self._local_name(child.tag) == name]

    def _local_name(self, tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

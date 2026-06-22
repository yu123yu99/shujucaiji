import os
import uuid
import hashlib
import re
import requests
import time
import shutil
import subprocess
from urllib.parse import urljoin, urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from src.config.config_manager import ConfigManager
from src.crawler.media_request_context import apply_media_referer
from src.crawler.request_credentials import apply_request_credentials
from src.crawler.url_redaction import redact_text_for_logs, redact_url_for_logs
from src.security.http_client import SafeHttpClient, close_response, iter_content_limited, read_text_limited

class M3U8Downloader:
    """
    流媒体 M3U8/HLS 分片视频下载与合并器。
    支持嵌套 M3U8 递归解析、多线程并发异步下载、指数退避重试、以及自适应二进制/FFmpeg 降级拼装合并。
    所有参数（如并发数、超时、FFmpeg 路径等）均从全局 config.yaml 读取，严禁硬编码。
    """
    def __init__(
        self,
        config_manager: ConfigManager,
        source_page_url: str | None = None,
    ):
        self.config = config_manager
        self.source_page_url = source_page_url

        # M3U8 专用配置读取
        self.max_workers = int(self.config.get("crawler.m3u8.max_workers", 4))
        self.ts_timeout = float(self.config.get("crawler.m3u8.ts_timeout_seconds", 10.0))
        self.ffmpeg_path = self.config.get("crawler.m3u8.ffmpeg_path", "")

        # 通用爬虫参数读取，保持与主爬虫一致，消除硬编码
        self.headers = self.config.get("crawler.headers", {})
        self.timeout = self.config.get("crawler.timeout_seconds", 15)
        self.max_retries = self.config.get("crawler.max_retries", 3)
        self.retry_delay = self.config.get("crawler.delay_seconds", 1.0)
        self.ua_pool = self.config.get("crawler.ua_pool", [])
        self.proxies = self.config.get("crawler.proxies", [])
        self.http_client = SafeHttpClient(self.config)
        self.max_manifest_bytes = int(self.config.get("crawler.security.max_html_bytes"))
        self.max_video_bytes = int(self.config.get("crawler.security.max_video_bytes"))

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

    def _get_proxy(self) -> dict:
        import random
        if not self.proxies:
            return None
        proxy = random.choice(self.proxies)
        return {"http": proxy, "https": proxy}

    def download(self, m3u8_url: str, save_dir: str) -> str:
        """
        开始执行 M3U8 下载并合并任务。
        返回最终合并后的本地视频物理绝对路径。
        """
        os.makedirs(save_dir, exist_ok=True)

        # 1. 递归解析并获取真实的 TS 链接列表
        ts_urls = self._parse_m3u8(m3u8_url)
        if not ts_urls:
            print(
                "[M3U8Downloader] 错误: 解析 "
                f"{redact_url_for_logs(m3u8_url)} 失败，未发现有效分片。"
            )
            return ""

        print(f"[M3U8Downloader] 成功解析，发现 {len(ts_urls)} 个 TS 视频分片，并发并发线程数: {self.max_workers}")

        # 2. 建立临时工作区（采用 URL 的唯一 MD5 哈希作为物理名称以支撑断点续传状态机）
        url_hash = hashlib.md5(m3u8_url.encode('utf-8')).hexdigest()
        temp_dir_name = f"temp_m3u8_{url_hash}"
        temp_dir = os.path.join(save_dir, temp_dir_name)
        os.makedirs(temp_dir, exist_ok=True)

        is_completed = False
        try:
            # 3. 多线程异步分片下载
            download_success = self._download_segments_concurrently(ts_urls, temp_dir)
            if not download_success:
                print("[M3U8Downloader] 错误: 部分视频切片下载失败。已保留现有切片，以便下次执行时断点续传。")
                return ""

            # 4. 合并分片
            filename = f"vid_{url_hash}.mp4"
            target_path = os.path.join(save_dir, filename)

            merge_ok = self._merge_segments(temp_dir, len(ts_urls), target_path)
            if merge_ok and os.path.exists(target_path) and os.path.getsize(target_path) > 0:
                print(f"[M3U8Downloader] 合并完成，成功输出归档视频: {target_path}")
                is_completed = True
                return target_path
            else:
                print("[M3U8Downloader] 错误: 视频合并处理异常。")
                return ""
        finally:
            # 5. 清理临时分片目录：只有在成功完成视频合并后，才物理移除临时工作区以回收磁盘
            # 下载失败或合并异常时保持工作区不删，为断点续传提供物理缓冲
            if is_completed and os.path.exists(temp_dir):
                shutil.rmtree(temp_dir)

    def _parse_m3u8(self, url: str) -> list:
        """
        获取并解析 M3U8 文件。支持递归检测二级 Master Playlist 码率流。
        """
        headers = self._get_headers(url)
        proxies = self._get_proxy()

        try:
            response = self.http_client.get(
                url,
                headers=headers,
                proxies=proxies,
                timeout=self.timeout,
                stream=True,
            )
            if response.status_code != 200:
                return []

            manifest = read_text_limited(
                response,
                chunk_size=int(self.config.get("crawler.download_chunk_size")),
                max_bytes=self.max_manifest_bytes,
            )
            close_response(response)
            lines = [line.strip() for line in manifest.split("\n") if line.strip()]
            if not lines or lines[0] != "#EXTM3U":
                return []

            # 检查是否为嵌套的 Master Playlist（包含其他的子 .m3u8 链路）
            sub_playlist = None
            for line in lines:
                if not line.startswith("#") and ".m3u8" in line:
                    sub_playlist = urljoin(url, line)
                    break

            if sub_playlist:
                print(
                    "[M3U8Downloader] 检测到多码率 Master Playlist，"
                    f"递归向下抓取子流: {redact_url_for_logs(sub_playlist)}"
                )
                return self._parse_m3u8(sub_playlist)

            # 解析真正的媒体分片地址；fMP4 播放列表必须先写入 EXT-X-MAP 初始化分片。
            ts_urls = []
            for line in lines:
                if line.startswith("#EXT-X-MAP:"):
                    match = re.search(r'URI=(?:"([^"]+)"|([^,]+))', line)
                    map_uri = (match.group(1) or match.group(2)).strip() if match else ""
                    if map_uri:
                        ts_urls.append(urljoin(url, map_uri))
                elif not line.startswith("#"):
                    ts_urls.append(urljoin(url, line))
            return ts_urls
        except Exception as e:
            print(
                "[M3U8Downloader] 获取 m3u8 发生异常: "
                f"{redact_text_for_logs(e)}"
            )
            return []

    def _download_segment(self, segment_url: str, index: int, temp_dir: str) -> bool:
        """
        下载单个 TS 视频切片，带指数退避重试保护。
        """
        dest_path = os.path.join(temp_dir, f"part_{index}.ts")

        # 若已下载过（例如断点/重试时），直接跳过
        if os.path.exists(dest_path) and os.path.getsize(dest_path) > 0:
            return True

        headers = self._get_headers(segment_url)
        proxies = self._get_proxy()

        for attempt in range(self.max_retries):
            try:
                response = self.http_client.get(
                    segment_url,
                    headers=headers,
                    proxies=proxies,
                    timeout=self.ts_timeout,
                    stream=True,
                )
                if response.status_code == 200:
                    with open(dest_path, "wb") as f:
                        for chunk in iter_content_limited(
                            response,
                            chunk_size=int(self.config.get("crawler.download_chunk_size")),
                            max_bytes=self.max_video_bytes,
                        ):
                            if chunk:
                                f.write(chunk)
                    close_response(response)
                    return True
            except Exception as e:
                # 指数退避重试
                if attempt < self.max_retries - 1:
                    sleep_time = self.retry_delay * (2.0 ** attempt)
                    time.sleep(sleep_time)
        return False

    def _download_segments_concurrently(self, ts_urls: list, temp_dir: str) -> bool:
        """
        使用进程内并发线程池，高速、异步下载所有 TS 分片。
        """
        success_flags = [False] * len(ts_urls)

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_index = {
                executor.submit(self._download_segment, url, i, temp_dir): i
                for i, url in enumerate(ts_urls)
            }

            for future in as_completed(future_to_index):
                index = future_to_index[future]
                try:
                    ok = future.result()
                    success_flags[index] = ok
                except Exception as exc:
                    print(
                        f"[M3U8Downloader] 切片 {index} 下载抛出未捕获异常: "
                        f"{redact_text_for_logs(exc)}"
                    )
                    success_flags[index] = False

        return all(success_flags)

    def _merge_segments(self, temp_dir: str, total_segments: int, target_path: str) -> bool:
        """
        自适应合并所有切片。
        优先使用纯二进制流式无损拼装（速度极快且 0 依赖）。
        如果 config 中配置了 FFmpeg 且其可用，则选用 FFmpeg 合并。
        """
        # 1. 检验 FFmpeg 是否可用
        use_ffmpeg = False
        if self.ffmpeg_path and os.path.exists(self.ffmpeg_path):
            use_ffmpeg = True

        if use_ffmpeg:
            try:
                # 写入 file_list.txt
                list_file_path = os.path.join(temp_dir, "file_list.txt")
                with open(list_file_path, "w", encoding="utf-8") as lf:
                    for i in range(total_segments):
                        # windows 路径中需要将反斜杠替换为正斜杠，以供 ffmpeg concat 正确识别
                        part_file = f"part_{i}.ts"
                        lf.write(f"file '{part_file}'\n")

                cmd = [
                    self.ffmpeg_path,
                    "-f", "concat",
                    "-safe", "0",
                    "-i", list_file_path,
                    "-c", "copy",
                    "-y",
                    target_path
                ]

                # 执行 FFmpeg 命令，屏蔽控制台弹窗与多余日志输出
                startupinfo = None
                if os.name == 'nt':
                    startupinfo = subprocess.STARTUPINFO()
                    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW

                proc = subprocess.run(cmd, startupinfo=startupinfo, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
                if proc.returncode == 0:
                    return True
                else:
                    print(f"[M3U8Downloader] FFmpeg 拼接失败，错误代码 {proc.returncode}，退避至纯二进制合并。")
            except Exception as ffmpeg_err:
                print(
                    "[M3U8Downloader] 调用 FFmpeg 异常: "
                    f"{redact_text_for_logs(ffmpeg_err)}，退避至纯二进制合并。"
                )

        # 2. 降级：纯二进制无损拼接（极速且绝对无外部依赖）
        try:
            with open(target_path, "wb") as target_file:
                for i in range(total_segments):
                    part_path = os.path.join(temp_dir, f"part_{i}.ts")
                    if not os.path.exists(part_path):
                        return False
                    with open(part_path, "rb") as pf:
                        target_file.write(pf.read())
            return True
        except Exception as binary_err:
            print(
                "[M3U8Downloader] 纯二进制无损合并异常: "
                f"{redact_text_for_logs(binary_err)}"
            )
            return False

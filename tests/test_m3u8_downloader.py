import os
import shutil
from src.crawler.m3u8_downloader import M3U8Downloader
from src.config.config_manager import ConfigManager

# 定义 Mock 响应类
class MockResponse:
    def __init__(self, text: str, content: bytes, status_code: int = 200):
        self.text = text
        self.content = content
        self.status_code = status_code

    def iter_content(self, chunk_size=1024):
        # 模拟生成器返回 chunk
        size = len(self.content)
        for i in range(0, size, chunk_size):
            yield self.content[i:i+chunk_size]

    def close(self):
        return None


class FakeSafeHttpClient:
    def get(self, url, **_kwargs):
        return mock_safe_http_get(url)


def mock_safe_http_get(url):
    if ".m3u8" in url:
        m3u8_content = """#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXTINF:10.0,
segment1.ts
#EXTINF:10.0,
segment2.ts
#EXT-X-ENDLIST"""
        return MockResponse(text=m3u8_content, content=b"", status_code=200)
    elif "segment1.ts" in url:
        return MockResponse(text="", content=b"PART_1_BINARY_DATA", status_code=200)
    elif "segment2.ts" in url:
        return MockResponse(text="", content=b"PART_2_BINARY_DATA", status_code=200)
    return MockResponse(text="", content=b"", status_code=404)


def test_m3u8_downloader_success(tmp_path):
    config = ConfigManager()
    config.set("crawler.m3u8.max_workers", 2)
    config.set("crawler.m3u8.ts_timeout_seconds", 2.0)
    # ffmpeg_path 设为空，以便降级为纯二进制拼接，这是最普适且 100% 能在单测环境跑通的路径
    config.set("crawler.m3u8.ffmpeg_path", "")

    save_dir = str(tmp_path / "m3u8_test")
    os.makedirs(save_dir, exist_ok=True)

    try:
        downloader = M3U8Downloader(config)
        downloader.http_client = FakeSafeHttpClient()
        test_url = "http://example.com/playlist.m3u8"

        output_path = downloader.download(test_url, save_dir)

        # 1. 检验是否成功输出了合并后的 mp4 文件
        assert output_path != ""
        assert os.path.exists(output_path)

        # 2. 读取合并后文件的内容，其应该为 PART_1 + PART_2 的字节拼装
        with open(output_path, "rb") as f:
            file_content = f.read()

        assert file_content == b"PART_1_BINARY_DATAPART_2_BINARY_DATA"

    finally:
        # 清理临时测试文件
        if os.path.exists(save_dir):
            shutil.rmtree(save_dir)


def test_m3u8_parser_includes_fragmented_mp4_initialization_segment():
    manifest = b"""#EXTM3U
#EXT-X-VERSION:7
#EXT-X-MAP:URI=\"init.mp4\"
#EXTINF:2.0,
segment-1.m4s
#EXTINF:2.0,
segment-2.m4s
#EXT-X-ENDLIST
"""

    class FragmentedClient:
        def get(self, _url, **_kwargs):
            return MockResponse(
                text=manifest.decode("utf-8"),
                content=manifest,
                status_code=200,
            )

    downloader = M3U8Downloader(ConfigManager())
    downloader.http_client = FragmentedClient()

    urls = downloader._parse_m3u8("https://cdn.example.test/audio/playlist.m3u8")

    assert urls == [
        "https://cdn.example.test/audio/init.mp4",
        "https://cdn.example.test/audio/segment-1.m4s",
        "https://cdn.example.test/audio/segment-2.m4s",
    ]


def test_m3u8_logs_do_not_expose_signed_query_parameters(tmp_path, capsys):
    class DeniedClient:
        def get(self, _url, **_kwargs):
            return MockResponse(text="", content=b"", status_code=403)

    downloader = M3U8Downloader(ConfigManager())
    downloader.http_client = DeniedClient()
    signed_url = (
        "https://cdn.example.test/playlist.m3u8"
        "?token=super-secret&signature=private-signature"
    )

    assert downloader.download(signed_url, str(tmp_path)) == ""

    output = capsys.readouterr().out
    assert "https://cdn.example.test/playlist.m3u8" in output
    assert "super-secret" not in output
    assert "private-signature" not in output

# 第三方组件与源码说明

数据采集平台 1.1.0 的离线安装包包含以下媒体解析运行时。实际打包版本与可执行文件 SHA-256 记录在安装目录的 `runtime-manifest.json` 中。

| 组件 | 固定版本 | 用途 | 许可证与源码 |
| --- | --- | --- | --- |
| yt-dlp | 2026.6.9 | 公开视频地址与格式解析 | [源码](https://github.com/yt-dlp/yt-dlp)；许可证文件随 Python 包元数据一并安装 |
| yt-dlp-ejs | 0.8.0 | yt-dlp JavaScript 挑战运行组件 | [源码](https://github.com/yt-dlp/ejs)；许可证文件随 Python 包元数据一并安装 |
| imageio-ffmpeg | 0.6.0 | 提供可离线使用的 FFmpeg 可执行文件 | [源码](https://github.com/imageio/imageio-ffmpeg)；许可证文件随 Python 包元数据一并安装 |
| Deno | 2.8.3 | yt-dlp JavaScript 运行时 | [源码](https://github.com/denoland/deno/tree/v2.8.3)；MIT 许可证文本位于安装目录 `licenses` |
| FFmpeg | 由 imageio-ffmpeg 0.6.0 提供 | 合并分离的音频与视频流 | [FFmpeg 源码与获取说明](https://ffmpeg.org/download.html#get-sources)；具体许可取决于该二进制的构建配置，可执行 `ffmpeg -version` 查看配置 |

平台不会在运行时自动升级这些组件。升级任何解析器、JavaScript 运行时或 FFmpeg 后，必须重新执行完整采集与安装包验收。

本文件不替代各上游项目的许可证。安装目录 `licenses` 中的上游许可证文本与包元数据具有优先效力。

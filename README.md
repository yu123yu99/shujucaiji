# 数据采集与训练准备平台

这是一个面向图像、视频、音频、文本、文档、表格、点云与通用二进制资产的数据准备平台。平台覆盖数据采集、素材导入、质量检查、处理加工、结构化标注、数据集版本固化、导出打包与训练交接清单生成。

平台定位很明确：为外部模型训练准备高质量、可追溯的数据，不在平台内执行模型训练。

## 核心能力

- 数据采集：支持图片、视频等媒体资源采集，提供静态解析、浏览器渲染、受限 `data:`/`blob:` 图片捕获、HLS/DASH、Archive metadata、yt-dlp 自动解析兜底、分页、站点画像、授权会话和结构化诊断。
- 数据管理：支持多类型资产入库、工作区管理、资产状态、血缘追踪和存储完整性检查。
- 数据处理：支持图片、视频、音频、点云等资产的处理任务队列与本地执行。
- 数据标注：支持结构化标注、批量标注、AI 预标注入口和标注质量统计。
- 数据集版本：支持按工作区固化数据集版本，生成可追溯的导出包和训练交接清单。
- 系统运维：提供健康检查、数据库恢复辅助、任务重试、日志与缓存清理机制。
- Windows 交付：支持离线安装包，内置 Python 运行时和依赖，普通用户不需要配置开发环境。

## 软件界面预览

全局大盘集中展示资产规模、标注覆盖率、数据质量、版本固化和训练准备状态，帮助用户快速判断下一步工作。

![数据采集与训练准备平台全局大盘](docs/images/platform-dashboard.png)

即时采集页面将采集配置、任务队列和媒体图库分区呈现；每个媒体资产使用独立卡片展示，不会互相重叠或遮挡。

![即时采集与图片库界面](docs/images/instant-crawler.png)

## 整体架构

平台采用**本地优先的模块化分层单体架构**：React 单页应用负责交互，FastAPI 负责 API 与流程编排，采集、资产、处理、标注、版本和导出能力按领域模块组织；SQLite/PostgreSQL 保存结构化元数据，本地文件系统保存原始素材、派生资产和导出包。耗时任务既可在单机模式本地执行，也可在专业模式下交给 Redis/Celery 队列。

它不是把所有能力拆成独立微服务。现阶段选择模块化单体，是为了在保持领域边界清晰的同时，降低普通用户安装、升级、备份和故障排查的成本；当部署规模扩大时，任务执行器和数据库可以独立扩展，而不需要改变用户工作流。

```mermaid
flowchart TB
    User["普通用户 / 数据工程人员"] --> Desktop["Windows 安装包、桌面快捷方式与托盘启动器"]
    Desktop --> Web["React + Vite 单页前端"]
    Web <-->|"REST API / WebSocket 状态"| API["FastAPI API 与流程编排层"]

    subgraph Domain["领域服务层"]
        Crawl["采集服务\n静态解析 / Playwright / Archive / HLS / DASH / yt-dlp"]
        Asset["资产目录与工作区\n状态 / 血缘 / 完整性"]
        Process["质量检查与预处理\n本地任务 / Celery 队列"]
        Annotate["人工标注与可选 AI 预标注"]
        Version["版本固化、格式转换与导出"]
    end

    API --> Crawl
    API --> Asset
    API --> Process
    API --> Annotate
    API --> Version

    Crawl --> PublicWeb["公开网页、公共媒体库或用户已授权会话"]
    Crawl --> Runtime["Playwright / Deno / yt-dlp / FFmpeg"]
    Process --> Queue["单机后台执行或 Redis + Celery"]

    Asset --> DB[("SQLite 或 PostgreSQL")]
    Process --> DB
    Annotate --> DB
    Version --> DB

    Crawl --> Files[("本地文件资产存储")]
    Process --> Files
    Annotate --> Files
    Version --> Export["版本清单、数据集包与训练交接材料"]
    Files --> Export

    OptionalAI["可选外部 AI API"] -. "仅用户主动执行智能标定时" .-> Annotate
```

### 架构分层与职责

| 层级 | 主要技术或模块 | 负责什么 | 为什么这样设计 |
| --- | --- | --- | --- |
| 桌面交付层 | NSIS 安装器、托盘启动器、内置运行时 | 安装、启动、停止、卸载和数据保留 | 让不懂编程的 Windows 用户也能离线安装和使用 |
| 表现层 | React、Vite、Lucide | 页面导航、采集配置、任务状态、标注与导出交互 | 单页应用适合数据工作台的高频交互和状态刷新 |
| API 与编排层 | FastAPI、Pydantic、REST、WebSocket | 参数校验、流程调度、进度与诊断反馈 | 明确前后端边界，同时兼顾同步操作和实时状态 |
| 领域服务层 | crawler、processor、annotation、dataset/exporter | 采集、质量处理、标注、版本固化和导出 | 按业务职责隔离变化，避免界面、数据库和采集实现互相绑死 |
| 任务执行层 | 本地后台任务、可选 Celery/Redis | 执行耗时处理和队列任务 | 单机开箱即用，专业部署时又能扩展吞吐量 |
| 数据持久层 | SQLite、PostgreSQL、文件资产目录 | 保存元数据、任务记录、血缘、原始与派生文件 | 结构化信息与大文件分离，便于追溯、备份和迁移 |
| 媒体运行时 | Playwright、Deno、yt-dlp、FFmpeg | 动态页面解析、视频源解析、分离音视频合并 | 提升公开媒体覆盖率，同时将复杂工具封装在平台内部 |

### 业务数据流

```mermaid
flowchart LR
    A["网页采集或本地导入"] --> B["来源、格式与完整性检查"]
    B --> C["去重、质量过滤与预处理"]
    C --> D["人工标注或用户主动启用 AI 预标注"]
    D --> E["复核、统计与就绪评估"]
    E --> F["数据集版本固化"]
    F --> G["格式转换、导出包与训练交接清单"]
    G --> H["外部训练系统"]
```

每个阶段都围绕资产 ID、工作区、任务记录和版本清单保留可追溯关系。平台的终点是生成可交付的数据集和训练交接材料，模型训练由外部训练框架或算力平台完成。

### 为什么采用这套架构

- **普通用户零配置优先**：默认 SQLite、本地任务和内置运行时，把 Python、Node.js、数据库和媒体工具的安装复杂度留在构建阶段。
- **本地数据与隐私优先**：素材、标注和导出默认留在用户电脑；普通采集不依赖云端 AI，也不会因为未配置 API Key 而不可用。
- **可追溯而不是只下载文件**：数据库记录资产状态、处理过程、标注和版本关系，文件目录保存实际内容，便于复现和审计。
- **单机与专业部署共用工作流**：SQLite 可切换为 PostgreSQL，任务执行可切换到 Redis/Celery，前端和核心业务流程无需重写。
- **高覆盖率但保留合规边界**：多级解析链路用于处理公开或已授权媒体；安全检查、`robots.txt`、授权和 DRM 边界不会为了“成功率”被绕过。
- **不绑定模型训练**：训练技术栈和算力变化快，平台专注数据准备，可向不同训练框架输出，避免把数据治理与某一种模型耦合。

### 主要源码目录

```text
frontend/                 React/Vite 前端与前端测试
src/api/                  FastAPI 路由、请求校验与状态接口
src/crawler/              图片/视频采集、浏览器渲染、媒体解析与诊断
src/processor/            质量检查、预处理和任务执行
src/db/                   SQLite/PostgreSQL 数据访问与迁移兼容
tests/                    后端单元、集成与安装器测试
packaging/windows/        Windows 离线安装包、启动器和卸载器
data/                     本地数据库、素材、运行记录与导出数据
dist/                     最终安装包；不进入 Git 提交
```

## 普通用户安装

推荐把安装包发给最终用户：

```text
dist\Shujucaiji_Setup_1.1.0.exe
```

用户在 Windows 上双击安装即可。安装和首次启动不要求目标电脑预装 Python、Node.js、PostgreSQL 或 Redis。

安装时可选择两种数据库模式：

- SQLite 单机版（推荐）：适合个人电脑、演示验收、本地数据准备；无需配置数据库。
- PostgreSQL/Redis 专业模式：适合已有数据库/队列环境或多人协作部署；需要自行准备 PostgreSQL/Redis 连接配置。

安装完成后桌面会出现“数据采集平台”快捷方式。双击后平台会启动后台服务，并在系统托盘中常驻，可从托盘打开、启动或停止平台。

> 注意：当前安装包未做商业代码签名，Windows 可能提示“未知发布者”或 SmartScreen 警告。这不影响功能，但正式公开发布时建议补充代码签名证书。

## 1 分钟快速入门

1. 双击桌面的“数据采集平台”，等待浏览器自动打开；首次使用保持默认的 SQLite 单机模式即可。
2. 进入“即时采集”，选择“图片采集”或“视频采集”，粘贴公开页面或已获授权页面的 URL。
3. 选择目标工作空间，填写来源授权状态和计划用途，然后先执行“站点预检”。
4. 预检通过后启动采集；动态页面可按诊断建议启用浏览器渲染，普通静态页面无需开启高级选项。
5. 采集完成后依次进入“预处理算子”和“智能标定”，完成质量处理、人工标注或用户主动启用的 AI 预标注。
6. 最后进入“训练准备”，检查就绪状态、固化数据集版本，并导出数据包和训练交接清单。

最短体验路径：复制 `https://books.toscrape.com/` → 即时采集 → 图片采集 → 将计划用途设为“研究验证”并按页面实际情况记录授权状态 → 站点预检 → 开始采集。普通采集过程不会调用外部 AI API。

## Windows 卸载与数据保留

可以通过以下方式卸载：

- Windows“设置 → 应用 → 已安装的应用”
- 开始菜单中的“卸载数据采集平台”
- 安装目录内的 `Uninstall.exe`

卸载器会自动识别安装时选择的数据库模式。默认保留用户数据，只有用户明确选择“彻底删除本地数据”并二次确认后，才会删除本机用户数据目录。

- SQLite 模式：彻底删除会删除本机 SQLite 数据库、导出文件、日志、缓存和配置。
- PostgreSQL/Redis 模式：彻底删除只清理本地配置、缓存、日志和导出文件，不会自动删除外部 PostgreSQL/Redis 数据。
- 静默卸载：始终保留用户数据，避免自动化卸载误删数据。

如果确实需要清理外部 PostgreSQL/Redis 数据，请先备份，再手动执行：

```powershell
dropdb -h <主机> -U <用户> <数据库名>
redis-cli -n <数据库编号> FLUSHDB
```

不要对共享 Redis 使用全库清理命令。

## 从源码运行

开发者或部署人员可以从源码运行。普通用户不建议使用这种方式。

### 环境要求

- Python 3.11
- Node.js/npm
- PostgreSQL（专业部署或源码默认开发场景）
- Redis/Celery（用于异步任务；缺失时部分任务可降级为本地后台执行）

本机开发环境示例：

```powershell
$env:PYTHON_EXE = "D:\Anaconda3\envs\shujucaiji\python.exe"
$env:POSTGRES_HOME = "D:\PostgreSQL"
$env:DATABASE_PASSWORD = "<本机 PostgreSQL 密码>"
.\run_platform.bat
```

也可以使用完整连接串覆盖数据库配置：

```powershell
$env:DATABASE_URL = "postgresql://postgres:<密码>@127.0.0.1:5432/shujucaiji"
```

### 使用 `.env`

将 `.env.example` 复制为 `.env`，再填写目标机器上的运行参数：

```powershell
Copy-Item .env.example .env
notepad .env
.\run_platform.bat
```

真实密码和外部服务密钥只应保存在 `.env` 或系统环境变量中，不要写入仓库。

## Docker 部署

如果目标机器已具备 Docker 环境，可以使用：

```powershell
Copy-Item .env.example .env
notepad .env
docker compose up -d --build
```

Docker 部署适合开发、测试或专业环境；普通 Windows 用户仍推荐使用离线安装包。

## 构建 Windows 离线安装包

在开发机上准备完整 Python 环境和 Deno 2.8.3 Windows x64 压缩包后构建：

```powershell
.\packaging\windows\build_installer.ps1 `
  -Version "1.1.0" `
  -RuntimeSource "D:\Anaconda3\envs\shujucaiji" `
  -DenoSource "D:\runtime-cache\deno-v2.8.3-x86_64-pc-windows-msvc.zip"
```

也可以用环境变量指定运行时来源：

```powershell
$env:SHUJICAIJI_RUNTIME_SOURCE = "D:\Anaconda3\envs\shujucaiji"
$env:SHUJICAIJI_DENO_SOURCE = "D:\runtime-cache\deno-v2.8.3-x86_64-pc-windows-msvc.zip"
.\packaging\windows\build_installer.ps1 -Version "1.1.0"
```

构建产物位于：

```text
dist\Shujucaiji_Setup_<版本号>.exe
```

构建过程会复制 Python、Playwright、yt-dlp 2026.6.9、yt-dlp-ejs 0.8.0、Deno 2.8.3、imageio-ffmpeg 0.6.0、后端源码、前端静态资源和卸载器配置。目标电脑安装后首次启动不需要联网。

安装目录中的 `runtime-manifest.json` 记录固定版本以及 Deno/FFmpeg 的 SHA-256；`licenses/THIRD_PARTY_NOTICES.md` 提供第三方许可证和源码获取说明。运行时不会自动升级这些组件。

如需临时替换应用图标，可使用：

```powershell
.\packaging\windows\build_installer.ps1 -IconSource "D:\path\to\app.ico"
```

或设置：

```powershell
$env:SHUJICAIJI_ICON_SOURCE = "D:\path\to\app.ico"
```

## 默认地址

源码开发模式下默认地址：

- 前端：`http://127.0.0.1:5173/`
- 后端：`http://127.0.0.1:8000/`
- 系统状态：`http://127.0.0.1:8000/api/config/system-status`

安装包模式下，用户通常只需要从桌面快捷方式或托盘打开平台。

## 开发者 API 文档

后端启动后会自动提供三种 API 入口：

- Swagger UI：`http://127.0.0.1:8000/docs`
- ReDoc：`http://127.0.0.1:8000/redoc`
- OpenAPI JSON：`http://127.0.0.1:8000/openapi.json`

业务 REST 接口统一使用 `/api` 前缀，协作状态 WebSocket 地址为 `ws://127.0.0.1:8000/ws`。Swagger UI 适合直接查看参数并调试接口，ReDoc 适合阅读，OpenAPI JSON 可用于生成客户端或导入 Postman、Apifox 等工具。

快速检查后端是否可用：

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/config/system-status
```

默认单用户安装模式不启用 API 鉴权。如果专业部署启用了 `server.auth.enabled`，请在 Swagger UI 的 **Authorize** 入口提供 Bearer Token 或 `X-API-Key`；数据库恢复、系统配置等管理接口需要管理员密钥。密钥只应放在 `.env`、系统环境变量或受保护的运行配置中，不要写入脚本、截图、Issue 或 Git 提交。

默认服务只绑定 `127.0.0.1`。如果要让局域网或外部系统访问，必须同时配置鉴权、允许主机、CORS 和 HTTPS 反向代理，不要直接把未鉴权的 `8000` 端口暴露到公网。

## 爬虫能力边界

平台提供的是通用媒体采集能力，不是“保证任何网站都能抓取”的万能爬虫。

适合：

- 公开可访问页面
- 常规图片、视频、`mp4`、`m3u8`、`mpd` 以及可合并的分离音视频资源
- 动态页面、iframe、受大小限制的 JSON/XHR 媒体线索，以及小型 `data:image`/可读取 `blob:` 图片
- 常规链路未发现视频时，可由 yt-dlp + Deno 自动解析公开视频；默认均衡质量、不超过 1080p
- 已配置 Cookie、请求头或登录会话的授权页面
- 有规律的分页、图库、列表页

不保证支持：

- 验证码、人机验证、强风控网站
- DRM 加密视频、直播录制或平台未公开的下载接口
- 未授权的付费内容或会员内容
- `robots.txt` 明确禁止的路径
- 内网、本机地址或非允许端口

实际使用前建议先运行采集预检，根据诊断结果配置站点画像、DOM 选择器、Cookie、浏览器渲染或分页策略。失败诊断会区分 robots 禁止、需要授权会话、403 拒绝、DRM、直播、格式不可用、FFmpeg 不可用、质量过滤、未发现媒体、超时、重定向超限、文件过大和浏览器运行时不可用，并给出对应处理建议。

### 已通过真实爬取验收的示例网站

以下公开练习网站已在 2026-06-21 使用本平台图片爬虫真实验收。验收采用静态页面采集、`robots.txt` 合规检查、默认图片质量过滤和去重规则，并将单站下载上限设为 5 张：

| 示例网站 | 可复制的采集地址 | 本次验收结果 | 适合验证 |
| --- | --- | --- | --- |
| Books to Scrape | `https://books.toscrape.com/` | 4 张有效图片，采集成功 | 常规商品列表、相对图片地址、质量过滤 |
| ScrapeMe | `https://scrapeme.live/shop/` | 2 张有效图片，采集成功；重复图片已自动过滤 | 商品图库、图片去重 |
| ScrapingCourse Ecommerce | `https://www.scrapingcourse.com/ecommerce/` | 5 张有效图片，采集成功 | 商品列表、常规静态图片下载 |

使用方法：进入“即时采集 → 采集设置 → 图片采集”，粘贴表格中的地址，先执行站点预检，再启动采集。普通采集不会调用外部 AI API。

以下公共素材站点已在 2026-06-21 至 2026-06-22 做过小流量真实爬取验收。验收时单站只保存 1 个有效媒体文件，用于证明平台链路可用，不代表可以无授权批量采集：

| 类型 | 示例网站 | 可复制的采集地址 | 本次验收结果 | 备注 |
| --- | --- | --- | --- | --- |
| 图片 | Pexels | `https://www.pexels.com/` | 1 张有效图片，浏览器渲染兜底采集成功 | 动态页面，依赖浏览器兜底 |
| 图片 | Pixabay | `https://pixabay.com/images/search/nature/` | 1 张有效图片，静态采集成功 | 建议使用具体搜索页 |
| 图片 | Unsplash | `https://unsplash.com/s/photos/nature` | 1 张有效图片，浏览器渲染兜底采集成功 | 首页/搜索页可能返回动态资源 |
| 图片 | Wallhaven | `https://wallhaven.cc/` | 1 张有效图片，浏览器渲染兜底采集成功 | 小图、Logo 会被质量过滤 |
| 图片 | 彼岸图网 | `http://pic.netbian.com/tupian/43216.html` | 1 张有效图片，静态采集成功 | 详情页比首页/分类页更稳定 |
| 图片 | 堆糖 | `https://www.duitang.com/search/?kw=%E9%A3%8E%E6%99%AF&type=feed` | 1 张有效图片，静态采集成功 | 网站结构可能随时变化 |
| 图片 | Wikimedia Commons | `https://commons.wikimedia.org/wiki/File:Earth_from_Space.jpg` | 1 张有效图片，静态采集成功 | 公共媒体库文件页 |
| 图片 | NASA APOD | `https://apod.nasa.gov/apod/astropix.html` | 1 张有效图片，静态采集成功 | 公共天文图片页 |
| 图片 | Public Domain Pictures | `https://www.publicdomainpictures.net/en/` | 1 张有效图片，静态采集成功 | 公共版权图片站 |
| 图片 | The Met Collection | `https://www.metmuseum.org/art/collection/search/436535` | 1 张有效图片，静态采集成功 | 博物馆藏品页 |
| 图片 | Wikipedia | `https://en.wikipedia.org/wiki/Earth` | 1 张有效图片，静态采集成功 | 百科页面，图标会被质量过滤 |
| 图片 | xkcd | `https://xkcd.com/303/` | 1 张有效漫画，静态采集成功 | 自动应用插画质量模式，装饰小图仍会被过滤 |
| 视频 | Mixkit | `https://mixkit.co/free-stock-video/` | 1 个有效 MP4，静态采集成功 | 公开视频素材站 |
| 视频 | Coverr | `https://coverr.co/videos/a-road-through-the-hills-4pvck6kfn9` | 1 个有效 MP4，静态采集成功 | 详情页更稳定；页面 HTML 较大 |
| 视频 | 抖音公开视频页 | `https://www.douyin.com/video/7149516763377933576` | 1 个有效视频，浏览器渲染兜底采集成功 | 只验证公开页面；不绕过登录、风控或授权限制 |
| 视频 | W3Schools HTML5 Video | `https://www.w3schools.com/html/html5_video.asp` | 1 个有效 MP4，静态采集成功 | 标准 HTML5 `<video>` 示例页 |
| 视频 | Wikimedia Commons 视频页 | `https://commons.wikimedia.org/wiki/File:NASA_Earth_Observing_Fleet_including_Landsat_8.ogv` | 1 个有效视频，静态采集成功 | 公共媒体库视频文件页 |
| 视频 | MediaElement.js | `https://www.mediaelementjs.com/` | 1 个有效 MP4，静态采集成功 | 常见 Web 播放器示例页 |
| 视频 | Archive.org | `https://archive.org/details/BigBuckBunny_328` | 1 个有效视频，公共 metadata 采集成功 | 自动选择较小的公开视频文件，避免详情页慢加载 |
| 视频 | Video.js Advanced | `https://videojs.com/advanced/` | 1 个有效视频，浏览器渲染采集成功 | 自动应用浏览器优先、frame 和网络资源嗅探 |
| 视频 | MDN `<video>` 文档 | `https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/video` | 1 个有效视频，浏览器渲染采集成功 | 从动态页面、frame 或网络响应中提取公开媒体 |
| 视频 | YouTube 公开视频 | `https://www.youtube.com/watch?v=jNQXAC9IVRw` | 1 个有效 MP4，yt-dlp 自动解析采集成功 | 2026-06-22 低流量验收；伪播放器 HTML 会被拒绝，不会误报为视频 |
| 视频 | Vimeo 公开视频 | `https://vimeo.com/76979871` | 1 个有效 MP4，分离音视频下载并由 FFmpeg 合并成功 | 2026-06-22 低流量验收；覆盖 fMP4 HLS 初始化分片 |

以下站点在本次验收中未列为“可稳定示例”：国家地理中文网曾出现 HTTPS 连接关闭/HTTP 502；花瓣搜索页和梨视频详情页曾未暴露可下载媒体；PICRYL 当前返回 403，平台诊断为 `access_denied`，不会绕过服务端拒绝；Bilibili 对测试路径的 `robots.txt` 不允许访问，平台诊断为 `robots_disallowed` 并合规阻止；yt-dlp 过去常用的 `BaW_jenozKc` 官方测试视频当前返回 `Video unavailable`，因此改用仍公开可访问的 YouTube 样例验收。国内在线电影网、动漫网等可能涉及版权风险的站点不作为示例，不建议用于验收或演示。

这些站点用于功能演示和验收，不代表平台可以绕过网站限制。网站内容、页面结构和 `robots.txt` 可能随时变化；若预检提示禁止访问、需要登录或存在风控，应停止采集或在取得授权后配置相应会话。质量过滤和内容去重也可能使实际入库数量少于页面图片数量。

## 外部 AI API 使用规则

普通网页采集只使用 HTML/DOM 解析、浏览器渲染、网络资源嗅探和媒体下载，不会自动调用 OpenAI、Claude、DeepSeek 等外部 AI API。

只有用户主动选择并执行以下智能标定功能时，平台才会调用已配置的外部 AI API：

- AI 预标注
- 图片或视频 Caption
- VQA 问答生成
- 其他明确标记为云端 AI 的标定操作

外部 API Key 默认留空。未配置 API Key 时，上述云端智能标定能力保持禁用，不影响普通采集、处理、人工标注、数据集固化和导出。

## 数据目录说明

常见运行数据目录：

- `data/database.db`：SQLite 本地数据库。
- `data/raw/`：原始采集或导入素材。
- `data/processed/`：处理后的派生素材。
- `data/exports/`：数据集导出包。
- `data/runs/`：数据集版本、任务运行记录和交接清单。
- `data/models/`：本地模型、ONNX 文件和索引文件。
- `data/logs/`：运行日志。
- `data/quarantine/`：清理或隔离出来的候选文件。

默认不要手动删除 `data/database.db`、`data/raw/`、`data/processed/` 和 `data/models/`，除非已经确认不需要其中的数据。

## 数据备份与迁移

Windows 安装版的用户数据默认位于：

```text
%LOCALAPPDATA%\ShujucaijiPlatformData
```

其中包含数据库、本地素材、处理结果、数据集版本、导出包、日志和本机运行配置。迁移前应确认没有正在执行的采集、处理、标注或导出任务，并从托盘停止平台，避免复制到一半的数据或 SQLite WAL 文件。

### SQLite 单机模式

SQLite 模式推荐备份整个用户数据目录，而不是只复制 `database.db`，因为数据库记录与 `raw`、`processed`、`runs`、`models`、`exports` 等文件资产需要保持一致。

```powershell
$source = Join-Path $env:LOCALAPPDATA "ShujucaijiPlatformData"
$target = "E:\ShujucaijiBackup\$(Get-Date -Format yyyyMMdd-HHmmss)"
New-Item -ItemType Directory -Path (Split-Path $target) -Force | Out-Null
Copy-Item -LiteralPath $source -Destination $target -Recurse
```

迁移到另一台电脑：

1. 在目标电脑安装相同版本或明确兼容的新版本，并启动一次后从托盘停止平台。
2. 将目标电脑现有的 `ShujucaijiPlatformData` 重命名保留，作为回滚副本。
3. 把备份目录复制到目标电脑的 `%LOCALAPPDATA%\ShujucaijiPlatformData`。
4. 启动平台，在全局大盘执行存储完整性扫描，并抽查素材、标注、版本和导出记录。

### PostgreSQL/Redis 专业模式

PostgreSQL 备份分为两部分，缺一不可：

- 在“系统健康 → PostgreSQL 备份与恢复”中创建并校验 `.dump` 数据库备份；平台同时生成 SHA-256 校验文件。
- 停止平台后，备份 `%LOCALAPPDATA%\ShujucaijiPlatformData`，保留本地素材、导出包、运行清单和 `.env` 配置。

恢复时先在目标设备准备 PostgreSQL，配置新的连接参数，再使用系统健康面板生成的恢复预检命令执行 `pg_restore`。执行恢复前必须停止平台并备份目标数据库；密码通过当前进程的 `PGPASSWORD` 或 PostgreSQL 凭据文件提供，不要写进命令脚本或仓库。

Redis 主要保存临时队列状态，不作为业务资产备份。迁移前应等待任务完成或安全停止任务；迁移后根据平台任务记录重新入队，不要直接复制 Redis 运行目录。

### 从源码模式迁移

源码运行时至少备份 `data/` 和本机 `.env`。如果配置将素材目录、模型目录或数据库放在项目外，还要同时备份这些外部路径。`.env` 可能包含数据库密码或 API Key，应使用加密磁盘或受控介质传输，且不要提交到 Git。

## 可安全清理的本地产物

通常可以清理：

- `build/windows-installer/`
- `.pytest_cache/`
- `__pycache__/`
- `.tmp/`
- `frontend/dist/`
- `data/logs/`
- `data/reports/`
- `data/quarantine/`
- `data/backups/`
- `data/demo_run/`

不要把 `dist/` 当作普通垃圾目录处理，因为其中可能包含当前可交付安装包。

## 常见故障排查 FAQ

### 双击桌面图标后没有打开页面怎么办？

先检查系统托盘中是否已有“数据采集平台”，尝试“打开平台”或“重新启动”。仍无法启动时，查看 `%LOCALAPPDATA%\ShujucaijiPlatformData\data\logs`；如果日志提示内置 Python、Deno、Playwright 或 FFmpeg 缺失，请使用同版本安装包执行修复安装。也应确认安全软件没有拦截本机 `127.0.0.1:8000`。

### 页面提示 Celery Worker 或 Redis 离线，平台还能使用吗？

SQLite 单机模式下，已支持的轻量任务会自动尝试本地执行；采集、浏览、人工标注等基本操作仍可使用。大批量处理、批量预标注和导出建议启动“高性能模式”。如果专业模式持续离线，请在“系统健康”中检查 Redis、Celery 和运行时预检结果。

### 网站预检通过，但没有采集到图片或视频怎么办？

优先使用具体详情页而不是网站首页，然后查看任务诊断中的失败类别。动态页面可启用浏览器渲染；页面结构稳定时可填写 CSS 选择器；授权页面应配置 Session Vault 会话。质量过滤、内容去重、文件大小限制和页面没有公开媒体直链，都可能使入库数量少于页面显示数量。

### 出现 `robots_disallowed`、`access_denied`、需要登录或 DRM 提示怎么办？

这些是平台的合规与访问边界，不属于程序崩溃。不要绕过 `robots.txt`、验证码、付费墙、DRM 或服务端风控。只有在取得合法授权后，才能配置 Cookie/请求头会话或联系网站方开放访问。

### 普通采集为什么没有使用我配置的 AI API？

这是预期行为。网页采集只使用静态解析、浏览器渲染、媒体解析与下载；只有用户主动展开并执行 AI 预标注、Caption、VQA 等智能标定功能时，才会调用已配置的外部 AI API。

### 采集按钮显示“先确认授权”怎么办？

当计划用途为“模型训练数据集”且授权状态仍为“待确认”时，平台会阻止启动。请根据素材的真实许可选择“已获得授权”“公有领域”或“许可协议允许”等状态；如果只是功能验证，可将计划用途改为“研究验证”，但仍应遵守网站条款和版权要求。

### 数据保存在哪里？卸载会删除吗？

Windows 安装版默认保存在 `%LOCALAPPDATA%\ShujucaijiPlatformData`。正常卸载和静默卸载默认保留数据；只有明确勾选“彻底删除本地数据”并二次确认后，SQLite 本地数据才会被删除。PostgreSQL/Redis 模式不会自动删除外部数据库数据。

### API 文档打不开怎么办？

先确认平台已经启动，并访问 `http://127.0.0.1:8000/api/config/system-status`。如果该地址也无法访问，请检查端口占用和运行日志；如果状态接口正常，再访问 `/docs`。专业部署启用鉴权后，接口调用还需要正确的 API Key 或 Bearer Token。

### 换电脑后数据库记录存在，但素材打不开怎么办？

这通常是只迁移了数据库、没有迁移文件资产导致的。应同时恢复完整用户数据目录，并在全局大盘重新执行存储完整性扫描。PostgreSQL 模式同样需要同时迁移数据库 dump 和本地文件目录。

## 验证命令

后端测试：

```powershell
& "D:\Anaconda3\envs\shujucaiji\python.exe" -m pytest -q
```

前端测试、代码检查和生产构建：

```powershell
cd frontend
npm run test -- --run
npm run lint
npm run build
```

Windows 安装器相关测试：

```powershell
& "D:\Anaconda3\envs\shujucaiji\python.exe" -m pytest tests\test_windows_desktop_installer.py -q
```

## 1.1.0 发布与完整性校验

普通 Windows 用户应从 [GitHub Release v1.1.0](https://github.com/yu123yu99/shujucaiji/releases/tag/v1.1.0) 下载 `Shujucaiji_Setup_1.1.0.exe`，不需要下载源码，也没有特殊安装路径要求。安装到中文目录或包含空格的目录均受支持。

本次发布安装包：

```text
文件名：Shujucaiji_Setup_1.1.0.exe
大小：377,832,124 bytes
SHA-256：BDAB6929F6CE47F0F1DF3F9E5561F0DFFF8321D0E0BAA478B3D09106F688A84B
```

下载后可在 PowerShell 中校验：

```powershell
Get-FileHash -Algorithm SHA256 .\Shujucaiji_Setup_1.1.0.exe
```

输出应与上面的 SHA-256 完全一致。当前安装包未做商业代码签名，因此 Windows 可能显示“未知发布者”或 SmartScreen 提示；这属于发布身份提示，不代表哈希校验失败。若安装包来源或哈希不一致，请不要运行。

项目的第三方组件、固定版本、许可证和源码获取说明见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。正式面向更广泛公众分发时，建议补充 Windows 代码签名证书，以改善安装信任体验。

# 数据采集与训练准备平台

这是一个面向图像、视频、音频、文本、文档、表格、点云与通用二进制资产的数据准备平台。平台覆盖数据采集、素材导入、质量检查、处理加工、结构化标注、数据集版本固化、导出打包与训练交接清单生成。

平台定位很明确：为外部模型训练准备高质量、可追溯的数据，不在平台内执行模型训练。

## 核心能力

- 数据采集：支持图片、视频等媒体资源采集，提供静态页面解析、浏览器渲染兜底、分页、站点画像、Cookie/会话配置和采集诊断。
- 数据管理：支持多类型资产入库、工作区管理、资产状态、血缘追踪和存储完整性检查。
- 数据处理：支持图片、视频、音频、点云等资产的处理任务队列与本地执行。
- 数据标注：支持结构化标注、批量标注、AI 预标注入口和标注质量统计。
- 数据集版本：支持按工作区固化数据集版本，生成可追溯的导出包和训练交接清单。
- 系统运维：提供健康检查、数据库恢复辅助、任务重试、日志与缓存清理机制。
- Windows 交付：支持离线安装包，内置 Python 运行时和依赖，普通用户不需要配置开发环境。

## 普通用户安装

推荐把安装包发给最终用户：

```text
dist\Shujucaiji_Setup_1.0.6.exe
```

用户在 Windows 上双击安装即可。安装和首次启动不要求目标电脑预装 Python、Node.js、PostgreSQL 或 Redis。

安装时可选择两种数据库模式：

- SQLite 单机版（推荐）：适合个人电脑、演示验收、本地数据准备；无需配置数据库。
- PostgreSQL/Redis 专业模式：适合已有数据库/队列环境或多人协作部署；需要自行准备 PostgreSQL/Redis 连接配置。

安装完成后桌面会出现“数据采集平台”快捷方式。双击后平台会启动后台服务，并在系统托盘中常驻，可从托盘打开、启动或停止平台。

> 注意：当前安装包未做商业代码签名，Windows 可能提示“未知发布者”或 SmartScreen 警告。这不影响功能，但正式公开发布时建议补充代码签名证书。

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

在开发机上使用完整 Python 环境构建安装包：

```powershell
.\packaging\windows\build_installer.ps1 -RuntimeSource "D:\Anaconda3\envs\shujucaiji"
```

也可以用环境变量指定运行时来源：

```powershell
$env:SHUJICAIJI_RUNTIME_SOURCE = "D:\Anaconda3\envs\shujucaiji"
.\packaging\windows\build_installer.ps1
```

构建产物位于：

```text
dist\Shujucaiji_Setup_<版本号>.exe
```

构建过程会复制 Python 运行时、依赖包、后端源码、前端静态资源、启动脚本和卸载器配置。目标电脑安装后首次启动不需要联网。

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

## 爬虫能力边界

平台提供的是通用媒体采集能力，不是“保证任何网站都能抓取”的万能爬虫。

适合：

- 公开可访问页面
- 常规图片、视频、`mp4`、`m3u8`、部分 `mpd` 资源
- 简单动态页面
- 已配置 Cookie、请求头或登录会话的授权页面
- 有规律的分页、图库、列表页

不保证支持：

- 验证码、人机验证、强风控网站
- DRM 加密视频或复杂签名接口
- 未授权的付费内容或会员内容
- `robots.txt` 明确禁止的路径
- 内网、本机地址或非允许端口

实际使用前建议先运行采集预检，根据诊断结果配置站点画像、DOM 选择器、Cookie、浏览器渲染或分页策略。

### 已通过真实爬取验收的示例网站

以下公开练习网站已在 2026-06-21 使用本平台图片爬虫真实验收。验收采用静态页面采集、`robots.txt` 合规检查、默认图片质量过滤和去重规则，并将单站下载上限设为 5 张：

| 示例网站 | 可复制的采集地址 | 本次验收结果 | 适合验证 |
| --- | --- | --- | --- |
| Books to Scrape | `https://books.toscrape.com/` | 4 张有效图片，采集成功 | 常规商品列表、相对图片地址、质量过滤 |
| ScrapeMe | `https://scrapeme.live/shop/` | 2 张有效图片，采集成功；重复图片已自动过滤 | 商品图库、图片去重 |
| ScrapingCourse Ecommerce | `https://www.scrapingcourse.com/ecommerce/` | 5 张有效图片，采集成功 | 商品列表、常规静态图片下载 |

使用方法：进入“即时采集 → 采集设置 → 图片采集”，粘贴表格中的地址，先执行站点预检，再启动采集。普通采集不会调用外部 AI API。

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

## 发布建议

交付普通用户时，优先提供 GitHub Release 中的安装包资产，而不是让用户下载源码。

正式公开发布前建议补齐：

- 自有或已授权的软件图标。
- Windows 代码签名证书。
- Release 页面中的安装包 SHA-256 校验值。
- 简短的安装和卸载说明。

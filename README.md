# shujucaiji

## 普通用户安装包

面向不熟悉环境配置的 Windows 用户，推荐构建自带 Python 与全部依赖的离线 `setup.exe` 安装包：

```powershell
.\packaging\windows\build_installer.ps1 -RuntimeSource "D:\Anaconda3\envs\shujucaiji"
```

也可以通过环境变量 `SHUJICAIJI_RUNTIME_SOURCE` 指定用于打包的完整 Python 环境。构建过程会复制该环境，并在复制后的路径执行完整依赖导入检查；依赖不完整时不会生成安装包。

生成的安装包位于 `dist\Shujucaiji_Setup_<版本号>.exe`。安装和首次启动均不需要联网，也不要求目标电脑预装 Python、Node.js、PostgreSQL 或 Redis。安装时可选择：

- 单机版 SQLite（推荐）：无需配置 PostgreSQL、Redis、Node.js，适合个人电脑。
- PostgreSQL/Redis 专业模式：适合已有数据库/队列环境或多人协作部署，首次启动会在用户本机生成 `.env` 模板。

安装完成后桌面会出现“数据采集平台”快捷方式，用户双击即可启动。平台会常驻系统托盘，可从托盘打开、启动或停止服务；卸载时会自动关闭相关后台进程并保留用户数据。

### Windows 卸载

可以从 Windows“设置 → 应用 → 已安装的应用”、开始菜单中的“卸载数据采集平台”，或安装目录内的 `Uninstall.exe` 启动卸载向导。卸载器会自动识别安装时选择的数据库模式，默认保留 `%LOCALAPPDATA%\ShujucaijiPlatformData` 用户数据；只有明确选择“彻底删除本地数据”并确认后才会删除该目录。

- SQLite 模式：彻底删除会一并删除本机 SQLite 数据库、标注数据、导出文件、日志和配置。
- PostgreSQL/Redis 模式：彻底删除只清除本地配置、缓存、日志和导出文件，绝不自动删除外部 PostgreSQL/Redis 数据。需要清理外部数据时，请先备份，再通过 pgAdmin 或 `dropdb -h <主机> -U <用户> <数据库名>` 删除 PostgreSQL 数据库；Redis 应先确认平台使用的逻辑库编号，再执行 `redis-cli -n <数据库编号> FLUSHDB`。不要对共享 Redis 使用全库清理命令。
- 静默卸载：始终保留用户数据，避免自动化操作误删。

## 可迁移部署配置

先将 `.env.example` 复制为 `.env`，再填写目标机器上的 Python、PostgreSQL 路径与
数据库密码。`run_platform.bat` 会自动读取该文件，Docker Compose 也会使用同一份
`.env` 完成 PostgreSQL 初始化。真实密码与外部服务密钥只保存在已被 Git 忽略的
`.env` 中，不要写入仓库。

Windows 原生启动：

```powershell
Copy-Item .env.example .env
notepad .env
.\run_platform.bat
```

其他机器使用 Docker 部署：

```powershell
Copy-Item .env.example .env
notepad .env
docker compose up -d --build
```

本项目是面向图像、视频、音频、文本、文档、表格、点云与二进制资产的通用数据准备平台。平台覆盖数据采集与导入、质量检查、处理加工、结构化标注、数据集版本固化和标准格式导出，为后续外部模型训练提供可追溯的数据输入；平台本身不执行模型训练。后端使用 Python，前端使用 Vite + React，默认数据库为本机 PostgreSQL。

## 环境

- Python：`D:\Anaconda3\envs\shujucaiji\python.exe`
- PostgreSQL：`D:\PostgreSQL`
- Node.js/npm：用于启动 `frontend` 前端工程
- Redis/Celery：用于异步任务；缺失时部分任务会降级为本地后台执行

数据库密码不写入 `config.yaml`。启动前通过环境变量或启动器交互输入：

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

## 启动

推荐使用启动器：

```powershell
.\run_platform.bat
```

启动器会检查 PostgreSQL，尝试启动 Redis/Celery，随后启动后端 `main.py` 与前端 Vite 服务。默认地址：

- 前端：`http://127.0.0.1:5173/`
- 后端：`http://127.0.0.1:8000/`
- 健康检查：`http://127.0.0.1:8000/api/config/system-status`

## 验证

```powershell
& "D:\Anaconda3\envs\shujucaiji\python.exe" -m pytest -q

cd frontend
npm test
npm run lint
npm run build
```

PostgreSQL 连通性可用 `D:\PostgreSQL\bin\pg_isready.exe` 和 `psql.exe` 做只读检查。

## 清理策略

可安全清理的运行产物：

- `.pytest_cache/`
- `frontend/dist/`
- 空的 `data/reports/`、`data/locks/`、`data/temp_uploads/`、`data/runs/`

按需清理的业务产物：

- `data/logs/`
- `data/exports/`
- `data/quarantine/`
- `data/backups/`
- `data/demo_run/`

默认不要清理：

- `data/models/`
- `data/raw/`
- `data/processed/`
- `data/database.db`

`bin/` 当前会被启动生命周期管理加入 `PATH`，不要当作普通缓存目录删除。

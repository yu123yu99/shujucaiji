# shujucaiji

本项目是面向图像、视频与点云数据采集/标注/训练的本地平台，后端使用 Python，前端使用 Vite + React，默认数据库为本机 PostgreSQL。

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

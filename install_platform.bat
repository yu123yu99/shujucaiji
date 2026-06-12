@echo off
chcp 65001 >nul
setlocal EnableExtensions
rem COLLECTIVE.AI Platform Installer / Environment Configurator

title COLLECTIVE.AI 平台环境配置与安装工具
color 0A

echo ==========================================================
echo           COLLECTIVE.AI 平台环境配置与一键安装程序
echo ==========================================================
echo.
echo 本工具用于在新设备上迁移项目后进行首次环境初始化与依赖安装。
echo 如果您已经配置过环境，请直接运行 [run_platform.bat] 启动平台。
echo.

if "%PYTHON_EXE%"=="" set "PYTHON_EXE=D:\Anaconda3\envs\shujucaiji\python.exe"
if "%FRONTEND_DIR%"=="" set "FRONTEND_DIR=%CD%\frontend"

echo [*] 步骤 1: 检测 Python 环境...
if not exist "%PYTHON_EXE%" goto :python_not_found_default

echo [OK] 检测到默认 Anaconda Python 环境: %PYTHON_EXE%
set "USE_DEFAULT_PY=Y"
set /p "USE_DEFAULT_PY=是否直接使用此默认 Python 环境？(Y/N, 默认 Y): "
echo [Debug] USE_DEFAULT_PY is "%USE_DEFAULT_PY%"
if /i "%USE_DEFAULT_PY%"=="Y" goto :python_ready
if /i "%USE_DEFAULT_PY%"=="Y " goto :python_ready
if /i "%USE_DEFAULT_PY%"=="" goto :python_ready
goto :scan_system_python

:python_not_found_default
echo [Info] 默认 Anaconda 路径下未找到 Python。
goto :scan_system_python

:scan_system_python
echo [Info] 正在寻找系统中的全局 Python...
where python >nul 2>nul
if %errorlevel% neq 0 goto :try_local_venv
goto :create_local_venv

:try_local_venv
if exist "%CD%\venv\Scripts\python.exe" (
    set "PYTHON_EXE=%CD%\venv\Scripts\python.exe"
    echo [OK] 检测到已存在本地虚拟环境 Python: %PYTHON_EXE%
    goto :python_ready
)
echo [Error] 系统中未找到任何 python.exe。
echo [Action] 请先安装 Python 3.11 并将其添加到系统 PATH，或者放置 to D:\Anaconda3\envs\shujucaiji\python.exe 后重试。
pause
exit /b 1

:create_local_venv
echo [Info] 系统全局 Python 已找到。
echo [Action] 正在当前目录下创建本地 Python 虚拟环境 (venv) ...
python -m venv venv
if errorlevel 1 goto :venv_failed
set "PYTHON_EXE=%CD%\venv\Scripts\python.exe"
echo [OK] 本地虚拟环境创建成功: %PYTHON_EXE%

echo [*] 正在升级本地 venv 的 pip 依赖并安装 requirements.txt (这需要一些时间，请耐心等待)...
"%PYTHON_EXE%" -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple
"%PYTHON_EXE%" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
if errorlevel 1 (
    echo [Warning] 依赖安装过程中出现部分警告或错误，请检查网络连接。
) else (
    echo [OK] Python 依赖库安装成功！
)
goto :python_ready

:venv_failed
echo [Error] 虚拟环境创建失败，请检查 Python 是否正确安装。
pause
exit /b 1

:python_ready
echo.
echo ==========================================================
echo [*] 步骤 2: 配置运行模式与数据库
echo ==========================================================
echo.
echo 请选择您要为此设备配置的平台运行模式:
echo [1] 极速绿色免配置模式 (使用本地 SQLite 数据库，0 依赖，即点即用)
echo [2] 生产协同标注模式   (需要本地已配置并运行 PostgreSQL + Redis)
echo.
set "RUN_MODE=1"
set /p "RUN_MODE=请输入选择 [1 或 2] (默认 1): "

rem 确保有 PyYAML 库支持配置文件读写
"%PYTHON_EXE%" -m pip install pyyaml -i https://pypi.tuna.tsinghua.edu.cn/simple >nul 2>&1

if "%RUN_MODE%"=="2" goto :setup_postgresql
goto :setup_sqlite

:setup_postgresql
echo [Info] 正在将配置更新为生产协同模式 (PostgreSQL)...
"%PYTHON_EXE%" -c "import yaml; f=open('config.yaml','r',encoding='utf-8'); cfg=yaml.safe_load(f); f.close(); cfg['database']['allow_sqlite_fallback']=False; cfg['database']['db_type']='postgresql'; f2=open('config.yaml','w',encoding='utf-8'); yaml.safe_dump(cfg,f2,default_flow_style=False,allow_unicode=True); f2.close()"
echo [OK] 配置文件已更新为 PostgreSQL 模式。
goto :step_node_check

:setup_sqlite
echo [Info] 正在将配置更新为绿色单机自愈模式 (SQLite)...
"%PYTHON_EXE%" -c "import yaml; f=open('config.yaml','r',encoding='utf-8'); cfg=yaml.safe_load(f); f.close(); cfg['database']['allow_sqlite_fallback']=True; cfg['database']['db_type']='sqlite'; f2=open('config.yaml','w',encoding='utf-8'); yaml.safe_dump(cfg,f2,default_flow_style=False,allow_unicode=True); f2.close()"
echo [OK] 配置文件已更新为 SQLite 模式。
goto :step_node_check

:step_node_check
echo.
echo ==========================================================
echo [*] 步骤 3: 检查并安装前端 Node.js 依赖
echo ==========================================================
echo.
where npm >nul 2>nul
if errorlevel 1 goto :no_npm
if not exist "%FRONTEND_DIR%\node_modules" goto :install_node_deps
goto :ask_reinstall_node

:no_npm
echo [Warning] 系统中未检测到 Node.js (npm)。
echo [Info] 如果您没有 Node.js 环境，平台将使用后端 API Server 直接托管已构建的静态资源文件 (dist)。
goto :finished

:install_node_deps
echo [Action] 检测到前端 node_modules 缺失，正在为您自动安装前端开发依赖 (npm install)...
cd /d "%FRONTEND_DIR%"
call npm install
cd /d "%~dp0"
echo [OK] Frontend dependencies installed.
goto :finished

:ask_reinstall_node
set "REINSTALL_NODE=N"
set /p "REINSTALL_NODE=检测到前端 node_modules 已存在，是否强制重新安装？(Y/N, 默认 N): "
if /i "%REINSTALL_NODE%"=="Y" goto :reinstall_node_deps
echo [Info] 跳过前端 node_modules 安装。
goto :finished

:reinstall_node_deps
echo [Action] 正在重新安装前端依赖...
cd /d "%FRONTEND_DIR%"
call npm install
cd /d "%~dp0"
echo [OK] 前端依赖包重新安装完成。
goto :finished

:finished
echo.
echo ==========================================================
echo [OK] COLLECTIVE.AI 平台环境配置与一键安装完成！
echo ==========================================================
echo 以后您可以直接双击运行主目录下的 [run_platform.bat] 极速启动平台。
echo.
pause

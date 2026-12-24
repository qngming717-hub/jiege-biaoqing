@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
cd /d "%~dp0"

echo ==============================================================
echo   抖音表情包转微信助手 · 纯本地开源版 (Windows 一键启动)
echo ==============================================================
echo.

echo [1/4] 检查 Python 3.10+ ...
set "SYS_PY="
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "SYS_PY=python"
if "%SYS_PY%"=="" (
  py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
  if not errorlevel 1 set "SYS_PY=py -3"
)
if "%SYS_PY%"=="" (
  echo [错误] 未检测到可用的 Python 3.10+。请先安装 Python 3.10+（勾选 Add Python to PATH）:
  echo        https://www.python.org/downloads/
  echo        或运行: winget install Python.Python.3.12
  pause
  exit /b 1
)

echo [2/4] 检测 FFmpeg ...
set "FF_FOUND=0"
if exist "%~dp0bin\ffmpeg.exe" set "FF_FOUND=1"
if "%FF_FOUND%"=="0" (
  where ffmpeg >nul 2>&1 && set "FF_FOUND=1"
)
if "%FF_FOUND%"=="0" (
  if exist "%USERPROFILE%\scoop\shims\ffmpeg.exe" set "FF_FOUND=1"
)
if "%FF_FOUND%"=="0" (
  if exist "%USERPROFILE%\scoop\apps\ffmpeg\current\bin\ffmpeg.exe" set "FF_FOUND=1"
)
if "%FF_FOUND%"=="0" (
  %SYS_PY% -c "from pathlib import Path; import os; p=Path(os.getenv('LOCALAPPDATA',''))/'Microsoft'/'WinGet'/'Packages'; raise SystemExit(0 if any(p.glob('*FFmpeg*/*/bin/ffmpeg.exe')) or any(p.glob('*FFmpeg*/bin/ffmpeg.exe')) else 1)" >nul 2>&1
  if not errorlevel 1 set "FF_FOUND=1"
)
if "%FF_FOUND%"=="0" (
  echo [提示] 尚未检测到 FFmpeg（动图 WebP/GIF 转码必需）。
  echo        方式 A（推荐）：打开终端运行  winget install Gyan.FFmpeg  后重开本脚本
  echo        方式 B（免安装）：将便携版 ffmpeg.exe 放到本目录的 bin\ffmpeg.exe
  echo.
)

echo [3/4] 准备虚拟环境与依赖 ...
if not exist ".venv\Scripts\python.exe" (
  echo 正在创建 .venv ...
  %SYS_PY% -m venv ".venv"
  if errorlevel 1 (
    echo [错误] 创建 .venv 失败。
    pause
    exit /b 1
  )
)

".venv\Scripts\python.exe" -c "import fastapi, uvicorn, PIL, httpx, segno, dotenv" >nul 2>&1
if errorlevel 1 (
  echo 正在安装 Python 依赖...
  ".venv\Scripts\python.exe" -m pip install -r "requirements.txt"
  if errorlevel 1 (
    echo 默认源安装失败，尝试使用官方 PyPI 源重试...
    ".venv\Scripts\python.exe" -m pip install -i https://pypi.org/simple -r "requirements.txt"
    if errorlevel 1 (
      echo 官方源安装失败，尝试使用清华 PyPI 镜像源重试...
      ".venv\Scripts\python.exe" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r "requirements.txt"
      if errorlevel 1 (
        echo [错误] 依赖安装失败，请检查网络或代理设置后重试。
        pause
        exit /b 1
      )
    )
  )
)

set "APP_PORT=8765"
if exist ".env" (
  for /f "usebackq tokens=1,2 delims==" %%A in (".env") do (
    if /i "%%A"=="PORT" set "APP_PORT=%%B"
  )
)

if /i "%~1"=="--check" (
  echo [预检通过] SYS_PY=%SYS_PY% FF_FOUND=%FF_FOUND% APP_PORT=!APP_PORT!
  exit /b 0
)

echo [4/4] 启动本地后端并打开电脑控制台 (http://127.0.0.1:!APP_PORT!/console) ...
".venv\Scripts\python.exe" -m backend.local.port_guard !APP_PORT!
if errorlevel 1 (
  pause
  exit /b 1
)
echo （关闭本窗口即可停止服务）
echo.
start "" cmd /c "timeout /t 2 /nobreak >nul & start "" "http://127.0.0.1:!APP_PORT!/console""
".venv\Scripts\python.exe" -m backend.main
pause

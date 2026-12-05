@echo off
rem One-step launcher for the local service on Windows.
rem First run: creates a Python environment, installs dependencies, downloads models.
setlocal EnableExtensions EnableDelayedExpansion
chcp 65001 >nul
title Sansan 本地服务
cd /d "%~dp0"

set "VENV_DIR=%~dp0server\.venv"
set "VENV_PY=%VENV_DIR%\Scripts\python.exe"
set "REQ=%~dp0server\requirements.txt"
set "UV="
set "BASE_PY="
where uv >nul 2>nul && set "UV=uv"

if not exist "%VENV_PY%" (
    echo [1/3] 首次运行：准备 Python 环境
    call :pick_python
    if defined BASE_PY (
        !BASE_PY! -m venv "%VENV_DIR%"
    ) else if defined UV (
        echo 没有找到合适的 Python，改用 uv 下载 Python 3.12 ...
        uv venv "%VENV_DIR%" --python 3.12
    ) else (
        goto :no_python
    )
    if not exist "%VENV_PY%" goto :venv_failed
)

echo [2/3] 检查依赖
call :install_deps
if errorlevel 1 goto :deps_failed

echo [3/3] 启动本地服务
pushd "%~dp0server"
"%VENV_PY%" -m sansan_core serve %*
set "EXIT_CODE=%errorlevel%"
popd
echo.
echo 服务已停止。
pause
exit /b %EXIT_CODE%

:pick_python
for %%V in (3.13 3.12 3.11 3.10) do (
    if not defined BASE_PY (
        py -%%V -c "import sys" >nul 2>nul && set "BASE_PY=py -%%V"
    )
)
if not defined BASE_PY (
    python -c "import sys; raise SystemExit(0 if (3, 10) <= sys.version_info < (3, 14) else 1)" >nul 2>nul && set "BASE_PY=python"
)
exit /b 0

:install_deps
if defined UV (
    uv pip install --python "%VENV_PY%" -r "%REQ%"
    if errorlevel 1 (
        echo 默认软件源安装失败，改用清华镜像重试 ...
        uv pip install --python "%VENV_PY%" -r "%REQ%" --index-url https://pypi.tuna.tsinghua.edu.cn/simple
        if errorlevel 1 exit /b 1
    )
) else (
    "%VENV_PY%" -m pip install --disable-pip-version-check -r "%REQ%"
    if errorlevel 1 (
        echo 默认软件源安装失败，改用清华镜像重试 ...
        "%VENV_PY%" -m pip install --disable-pip-version-check -r "%REQ%" -i https://pypi.tuna.tsinghua.edu.cn/simple
        if errorlevel 1 exit /b 1
    )
)
rem The server reads SANSAN_ASR_DEVICE / SANSAN_MT_DEVICE; skip the CUDA
rem libraries when either one forces the CPU.
set "FORCE_CPU="
if /i "%SANSAN_ASR_DEVICE%"=="cpu" set "FORCE_CPU=1"
if /i "%SANSAN_MT_DEVICE%"=="cpu" set "FORCE_CPU=1"
where nvidia-smi >nul 2>nul
if not errorlevel 1 if not defined FORCE_CPU (
    echo 检测到 NVIDIA 显卡，安装 CUDA 运行库（首次约 2 GB）...
    call :install_gpu_libs
)
exit /b 0

:install_gpu_libs
if defined UV (
    uv pip install --python "%VENV_PY%" nvidia-cublas-cu12 nvidia-cudnn-cu12
) else (
    "%VENV_PY%" -m pip install --disable-pip-version-check nvidia-cublas-cu12 nvidia-cudnn-cu12
)
if errorlevel 1 echo CUDA 运行库安装失败，服务将改用 CPU。
exit /b 0

:no_python
echo.
echo 没有找到 Python 3.10 - 3.13。
echo 请先安装 Python 3.12：https://www.python.org/downloads/
echo 安装时勾选 "Add python.exe to PATH"，然后重新运行 start.bat。
echo.
pause
exit /b 1

:venv_failed
echo.
echo Python 环境创建失败：%VENV_DIR%
echo.
pause
exit /b 1

:deps_failed
echo.
echo 依赖安装失败，请检查网络后重试。
echo.
pause
exit /b 1

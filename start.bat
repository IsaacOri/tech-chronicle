@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 科技圈大事记
setlocal
echo.
echo   科技圈大事记 · 正在启动...
echo   请保持这个窗口开着，关闭窗口网站就停止运行。
echo.

set "PY="
python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY (
  py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  echo   没有找到可用的 Python。请先安装 Python 3，安装时勾选 Add Python to PATH。
  echo   下载地址：https://www.python.org/downloads/
  echo.
  pause
  exit /b 1
)

%PY% server.py --open
echo.
echo   服务已经停止。下次使用时再双击 start.bat 即可。
pause

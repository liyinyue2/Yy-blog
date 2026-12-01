@echo off
rem ---------------------------------------------------------------
rem  长期运行开发实例（不随 AI 会话结束而退出）
rem  用法：双击本文件，或在 cmd 里执行 scripts\dev.bat [端口]
rem  停止：在本窗口按 Ctrl+C
rem ---------------------------------------------------------------
setlocal
set "PORT=%~1"
if "%PORT%"=="" set "PORT=3002"
cd /d "%~dp0.."
if not exist ".run" mkdir ".run"
echo [dev] 启动 Y's Space  http://127.0.0.1:%PORT%
echo [dev] 日志 .run\dev-%PORT%.log，按 Ctrl+C 停止
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%

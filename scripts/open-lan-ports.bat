@echo off
rem ================================================================
rem  One-click LAN firewall config
rem  Allows inbound TCP ports 3000-3010 (covers 3001 FreeLLMAPI,
rem  3002 Y's Space, and future instances on this range).
rem  Double-click to run; it self-elevates via UAC.
rem ================================================================
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting administrator privileges...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
netsh advfirewall firewall add rule name="LAN-TCP-3000-3010" dir=in action=allow protocol=TCP localport=3000-3010 >nul
echo.
echo [OK] Firewall rule added: inbound TCP 3000-3010 allowed.
echo      LAN devices can now reach services on these ports.
echo      Example: http://10.11.126.167:3002/
echo.
echo You can close this window.
pause

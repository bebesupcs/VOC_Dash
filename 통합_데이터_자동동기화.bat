@echo off
chcp 65001 >nul
cd /d "D:\dev\VOC리포트"

if not exist "X:\11. VOC, CCM 자료 등" (
    net use X: "\\CX-NAS\DATA" /persistent:yes >nul 2>&1
)

python "D:\dev\VOC리포트\scripts\fast_unified_sync.py" --sync-api
exit /b %ERRORLEVEL%

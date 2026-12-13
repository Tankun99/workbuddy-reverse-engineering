@echo off
REM retk.cmd - Windows 统一入口（调用同目录下的 retk Python 脚本）
setlocal
set "HERE=%~dp0"
where python >nul 2>nul
if %ERRORLEVEL%==0 (
  python "%HERE%retk" %*
) else (
  py -3 "%HERE%retk" %*
)
endlocal

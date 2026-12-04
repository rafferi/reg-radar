@echo off
setlocal
cd /d "%~dp0"
if exist "dist\index.html" goto run

where npm.cmd >nul 2>nul
if errorlevel 1 (
    echo Install Node.js 24, then run Start-demo.cmd again.
    pause
    exit /b 1
)

pushd "%~dp0..\frontend" || exit /b 1
call npm.cmd ci --ignore-scripts --no-audit --no-fund
if errorlevel 1 goto build_failed
set "VITE_SAVED_SCENARIO=1"
call npm.cmd run build -- --outDir ../demo/dist --emptyOutDir
if errorlevel 1 goto build_failed
popd

:run
where py >nul 2>nul
if errorlevel 1 (
    python serve.py --open %*
) else (
    py -3.12 serve.py --open %*
)
if not errorlevel 1 exit /b 0
echo Check that Python 3.12 is installed and port 8765 is available.
pause
exit /b 1

:build_failed
popd
echo The frontend build failed. Check the npm output above.
pause
exit /b 1

@echo off
setlocal EnableExtensions
pushd "%~dp0"

where node >nul 2>nul
if errorlevel 1 (
    echo [Error] Node.js not detected. Please install Node.js 20+.
    pause
    exit /b 1
)

echo [NextStop Desktop] Step 1/3: Building latest frontend bundle...
pushd "..\frontend"
if not exist "node_modules" (
    call npm ci --registry=https://registry.npmmirror.com
)
call npm run build
if errorlevel 1 (
    popd
    echo [Error] Frontend build failed.
    pause
    exit /b 1
)
popd

if exist "node_modules\electron\dist\electron.exe" goto :run_backend
echo [NextStop Desktop] Installing Electron and electron-builder...
set "ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/"
call npm install --registry=https://registry.npmmirror.com
if errorlevel 1 (
    echo [Error] npm install failed. Check network or mirror settings.
    pause
    exit /b 1
)

:run_backend
if exist "..\.venv\Scripts\python.exe" (
    echo [NextStop Desktop] Step 2/3: Bundling standalone Python backend executable...
    "..\.venv\Scripts\python.exe" build_backend.py
    if errorlevel 1 (
        echo [Error] Backend executable build failed.
        pause
        exit /b 1
    )
)

echo [NextStop Desktop] Step 3/3: Packaging Windows NSIS installer and Portable EXE in desktop\dist...
call npm run build
set "EXIT_CODE=%errorlevel%"
popd
if not "%EXIT_CODE%"=="0" pause
exit /b %EXIT_CODE%

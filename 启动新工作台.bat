@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "UV_PROJECT_ENVIRONMENT=%~dp0.venv-web"
where uv >nul 2>nul || (echo Install uv first. & goto fail)
if /i "%~1"=="--rebuild" goto build
if exist "frontend\dist\index.html" goto launch
:build
where npm >nul 2>nul || (echo Install Node.js 24 first. & goto fail)
pushd frontend || goto fail
call npm ci || goto fail
call npm run build
if errorlevel 1 goto fail
popd
:launch
uv run --locked --python 3.12 --no-dev --extra desktop web_studio.py
if not errorlevel 1 exit /b 0
:fail
echo Check uv, Node.js 24, WebView2 and the error above. Retry after fixing the dependency.
pause
exit /b 1

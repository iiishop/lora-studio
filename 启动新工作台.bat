@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "UV_PROJECT_ENVIRONMENT=%~dp0.venv-web"
if exist "frontend\dist\index.html" goto launch
pushd frontend || goto fail
call npm ci && call npm run build
if errorlevel 1 goto fail
popd
:launch
uv run --locked --python 3.12 --no-dev --extra desktop web_studio.py
if not errorlevel 1 exit /b 0
:fail
echo Check uv, Node.js and the error above.
pause
exit /b 1

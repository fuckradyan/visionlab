@echo off
setlocal
pushd "%~dp0.." || exit /b 1
set "local=compose.visionlab.local.yml"
if exist docker-compose.override.yml set "local=docker-compose.override.yml"
set "VISIONLAB_REVISION="
for /f %%G in ('git rev-parse HEAD 2^>nul') do set "VISIONLAB_REVISION=%%G"
if not exist tmp mkdir tmp
set "stack=docker compose -p ai-lab -f docker-compose.yml -f %local% -f compose.visionlab.yml"
echo Building VisionLab and PyTorch. Log: %CD%\tmp\visionlab.log
%stack% config --quiet > "tmp\visionlab.log" 2>&1
if errorlevel 1 goto failed
%stack% pull --policy missing db >> "tmp\visionlab.log" 2>&1
if errorlevel 1 goto failed
%stack% build trainer app >> "tmp\visionlab.log" 2>&1
if errorlevel 1 goto failed
echo Testing signup, roles, dataset import, preflight and training retries in an isolated container...
docker run --rm --network none -e DJANGO_DB=sqlite -e LATEST_VERSION_CHECK=false -e LABEL_STUDIO_BASE_DATA_DIR=/tmp/visionlab-check -e COLLECT_ANALYTICS=false -e SENTRY_RATE=0 -e LOG_DIR=/tmp/visionlab-logs -e PYTHONPATH=/label-studio/label_studio --entrypoint /label-studio/.venv/bin/python ai-lab/label-studio:baseline /label-studio/label_studio/manage.py test visionlab.tests visionlab.test_quality --noinput -v 1 >> "tmp\visionlab.log" 2>&1
if errorlevel 1 goto failed
echo Classroom tests passed.
echo Starting the trainer...
%stack% up -d --no-build --pull never --no-deps --force-recreate trainer >> "tmp\visionlab.log" 2>&1
if errorlevel 1 goto failed
%stack% exec -T trainer python -c "import time,pathlib; p=pathlib.Path('/vision-jobs/heartbeat'); start=time.time(); assert any(time.sleep(1) or (p.exists() and p.stat().st_mtime>=start) for _ in range(60))" >> "tmp\visionlab.log" 2>&1
if errorlevel 1 goto failed
%stack% up -d --no-build --pull never --no-recreate db >> "tmp\visionlab.log" 2>&1
if errorlevel 1 goto failed
%stack% up -d --no-build --pull never --no-deps --force-recreate app nginx >> "tmp\visionlab.log" 2>&1
if errorlevel 1 goto failed
echo Waiting for VisionLab...
for /l %%N in (1,1,45) do (
  curl.exe -fsS --max-time 4 http://localhost:8080/user/login/ 2>> "tmp\visionlab.log" | findstr /C:"VisionLab" >nul
  if not errorlevel 1 goto ready
  powershell.exe -NoProfile -NonInteractive -Command "Start-Sleep -Seconds 2"
)
:failed
echo VisionLab failed. Last errors from tmp\visionlab.log:
if exist tmp\visionlab.log powershell.exe -NoProfile -Command "Get-Content -LiteralPath 'tmp\visionlab.log' -Tail 160 | Select-String -Pattern 'Error:|ERROR|failed to|denied|not found|unhealthy|FAIL|Traceback|Exception|AssertionError|Unauthorized:' | Select-Object -Last 8 | ForEach-Object { $_.Line }"
echo Full log: %CD%\tmp\visionlab.log
popd
exit /b 1
:ready
if "%VISIONLAB_DEMO%"=="0" goto launched
echo Checking the local demo dataset...
%stack% exec -T -e LATEST_VERSION_CHECK=false -e COLLECT_ANALYTICS=false -e SENTRY_RATE=0 app /label-studio/.venv/bin/python /label-studio/label_studio/manage.py visionlab_demo
if errorlevel 1 goto failed
:launched
echo VisionLab ready at http://localhost:8080/
echo VisionLab and trainer ready >> "tmp\visionlab.log"
popd
exit /b 0

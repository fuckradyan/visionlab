@echo off
setlocal
pushd "%~dp0.." || exit /b 1
if not exist tmp mkdir tmp
echo Running isolated Label Studio checks. Logs are in %CD%\tmp
set "result=0"
for %%S in (backend editor) do (
    echo Building and testing %%S...
    docker compose -f compose.audit.yml run --rm --build -T %%S > "tmp\audit-%%S.log" 2>&1
    if errorlevel 1 (
        echo FAILED - see tmp\audit-%%S.log
        set "result=1"
    ) else (
        echo PASSED - see tmp\audit-%%S.log
    )
)
popd
exit /b %result%

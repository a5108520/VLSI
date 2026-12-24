@echo off
setlocal
pushd "%~dp0"
if "%PORT%"=="" set PORT=3000
if "%HOST%"=="" set HOST=127.0.0.1
where node >nul 2>&1 || (echo Node.js 22.5 or newer is required. & pause & exit /b 1)
if not exist data\skill.db (
  if "%SKILL_START_EMPTY%"=="1" (
    echo No database found. Creating an EMPTY database...
    node src\seed.js --empty
  ) else (
    echo No database found. Creating placeholder example data...
    node src\seed.js
  )
)
echo Starting Skill Dashboard on http://%HOST%:%PORT%/
echo Stop it with Ctrl+C.
node src\server.js
popd
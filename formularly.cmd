@echo off
rem Formularly launcher for Windows: runs the native application binary and
rem builds it with Cargo on first use when only the source tree is present.
setlocal EnableExtensions
set "RC=0"
set "HERE=%~dp0"
set "BIN="
if defined FORMULARLY_BIN if exist "%FORMULARLY_BIN%" set "BIN=%FORMULARLY_BIN%"
if not defined BIN if exist "%HERE%bin\formularly.com" set "BIN=%HERE%bin\formularly.com"
if not defined BIN if exist "%HERE%bin\formularly.exe" set "BIN=%HERE%bin\formularly.exe"
if not defined BIN if exist "%HERE%target\release\formularly-console.exe" set "BIN=%HERE%target\release\formularly-console.exe"
if not defined BIN if exist "%HERE%target\release\formularly.exe" set "BIN=%HERE%target\release\formularly.exe"
if not defined BIN if exist "%HERE%native\target\release\formularly-console.exe" set "BIN=%HERE%native\target\release\formularly-console.exe"
if not defined BIN if exist "%HERE%native\target\release\formularly.exe" set "BIN=%HERE%native\target\release\formularly.exe"
if not defined BIN (
  where formularly.exe >nul 2>nul
  if not errorlevel 1 set "BIN=formularly.exe"
)
if not defined BIN (
  where cargo.exe >nul 2>nul
  if not errorlevel 1 (
    pushd "%HERE%" >nul
    cargo build --release -p formularly-cli 1>&2
    popd >nul
    if exist "%HERE%target\release\formularly.exe" set "BIN=%HERE%target\release\formularly.exe"
  )
)
if not defined BIN (
  echo Formularly binary not found. Build it with: cargo build --release -p formularly-cli 1>&2
  exit /b 1
)
set "FORMULARLY_ROOT=%HERE%"
"%BIN%" %*
set "RC=%ERRORLEVEL%"
rem Pause only for double-clicks from Explorer, never for a console or script.
echo %cmdcmdline% | find /i "/c" >nul
if not errorlevel 1 if "%RC%" neq "0" pause
exit /b %RC%

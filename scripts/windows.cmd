@echo off
setlocal
cd /d %~dp0..
set "CARGO_HOME=%CD%\.cargo-cache"
set "CARGO_TARGET_DIR=%CD%\target"
set "TMP=%CD%\tmp"
set "TEMP=%TMP%"
if not exist tmp mkdir tmp
call "%ProgramFiles%\Microsoft Visual Studio\2022\Community\Common7\Tools\VsDevCmd.bat" -arch=x64 -host_arch=x64 >nul
cargo %*

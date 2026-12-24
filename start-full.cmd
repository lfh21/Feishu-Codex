@echo off
setlocal
cd /d "%~dp0"
echo Feishu Codex - enable Full Access for the first paired account
echo After confirmation in Feishu, tasks can access the network and files
echo outside the workspace with the privileges of this Windows user.
choice /C YN /N /M "Allow this for the first pairing? [Y/N] "
if not "%errorlevel%"=="1" exit /b
call "%~dp0start.cmd" --allow-full-access %*

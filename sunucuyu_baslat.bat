@echo off
rem RelayHub - sunucuyu baslatir. Ek parametreler server.py'ye aktarilir
rem Ornek: sunucuyu_baslat.bat --test-mode
cd /d "%~dp0"
title RelayHub Sunucu
set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY (
  echo [HATA] Python bulunamadi. python.org adresinden Python 3.11+ kurun
  echo        ve kurulumda "Add Python to PATH" kutusunu isaretleyin.
  pause
  exit /b 1
)
echo RelayHub sunucusu baslatiliyor... Durdurmak icin Ctrl+C
echo.
%PY% server.py %*
echo.
echo Sunucu kapandi.
pause
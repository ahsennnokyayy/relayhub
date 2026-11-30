@echo off
rem RelayHub - sohbet penceresini acar. Ek parametreler client.py'ye aktarilir
rem Ornek: istemciyi_baslat.bat --host 192.168.1.20 --user ayse
cd /d "%~dp0"
title RelayHub Istemci
set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY (
  echo [HATA] Python bulunamadi. python.org adresinden Python 3.11+ kurun
  echo        ve kurulumda "Add Python to PATH" kutusunu isaretleyin.
  pause
  exit /b 1
)
%PY% client.py %*
if errorlevel 1 (
  echo.
  echo [HATA] Istemci bir hatayla kapandi. Yukaridaki mesaji grup kanalina iletin.
  pause
)
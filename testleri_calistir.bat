@echo off
rem RelayHub - tum unit testleri calistirir
cd /d "%~dp0"
title RelayHub Testler
set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY (
  echo [HATA] Python bulunamadi. python.org adresinden Python 3.11+ kurun
  echo        ve kurulumda "Add Python to PATH" kutusunu isaretleyin.
  pause
  exit /b 1
)
%PY% --version
%PY% -m unittest discover tests -v
echo.
if errorlevel 1 (echo [SONUC] Bazi testler BASARISIZ.) else (echo [SONUC] Tum testler gecti.)
pause
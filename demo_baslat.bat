@echo off
rem RelayHub - sunum demosu: 1 sunucu + 3 sohbet penceresi (ayni bilgisayarda)
cd /d "%~dp0"
title RelayHub Demo
set "PY="
where python >nul 2>nul && set "PY=python"
if not defined PY where py >nul 2>nul && set "PY=py"
if not defined PY (
  echo [HATA] Python bulunamadi. python.org adresinden Python 3.11+ kurun
  echo        ve kurulumda "Add Python to PATH" kutusunu isaretleyin.
  pause
  exit /b 1
)
echo Sunucu aciliyor...
start "RelayHub Sunucu" cmd /k %PY% server.py
timeout /t 3 /nobreak >nul
echo 3 sohbet penceresi aciliyor...
start "RelayHub - ali"    cmd /c %PY% client.py --host 127.0.0.1 --user ali
start "RelayHub - ayse"   cmd /c %PY% client.py --host 127.0.0.1 --user ayse
start "RelayHub - mehmet" cmd /c %PY% client.py --host 127.0.0.1 --user mehmet
echo.
echo Hazir. Her pencerede bir sifre girip "Kayit Ol" (ilk sefer) veya "Giris Yap" deyin.
echo Demo bitince sunucu penceresinde Ctrl+C ile sunucuyu kapatin.
timeout /t 8 >nul
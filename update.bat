@echo off
rem Aktualisiert das Dashboard auf die neueste Version von GitHub.
rem Die Datei .env und der Ordner data (Messwerte) bleiben unveraendert.
rem Vorher das schwarze Fenster des laufenden Dashboards schliessen.

cd /d "%~dp0"

set "UPD_URL=https://github.com/TheFunkynator/Smart-Home/archive/refs/heads/claude/tapo-sensors-dashboard-09mvk8.zip"
set "UPD_DIR=%TEMP%\smart-home-update"

echo Lade die neueste Version herunter ...
rd /s /q "%UPD_DIR%" 2>nul
mkdir "%UPD_DIR%"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri '%UPD_URL%' -OutFile '%UPD_DIR%\update.zip' -UseBasicParsing; Expand-Archive -Path '%UPD_DIR%\update.zip' -DestinationPath '%UPD_DIR%\neu' -Force"
if errorlevel 1 goto fehler

set "UPD_SRC="
for /d %%D in ("%UPD_DIR%\neu\*") do set "UPD_SRC=%%D"
if not defined UPD_SRC goto fehler

echo Ersetze Programmdateien ...
robocopy "%UPD_SRC%" "%~dp0." /E /XD .venv data .git __pycache__ /XF .env update.bat /NFL /NDL /NJH /NJS /NP >nul
if errorlevel 8 goto fehler

rd /s /q "%UPD_DIR%" 2>nul
echo.
echo Fertig. Starte das Dashboard jetzt neu mit start.bat.
pause
exit /b 0

:fehler
echo.
echo Die Aktualisierung hat nicht geklappt. Dashboard und Daten sind unveraendert.
echo Pruefe die Internetverbindung oder lade die ZIP-Datei von Hand herunter.
pause
exit /b 1

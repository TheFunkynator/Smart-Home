@echo off
rem Startet das Raumklima-Dashboard unter Windows.
rem Beim ersten Start wird die benötigte Software automatisch installiert.

cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Erster Start: Software wird installiert, das dauert einen Moment ...
    py -3 -m venv .venv
    if errorlevel 1 (
        echo Python wurde nicht gefunden. Bitte Python 3.10 oder neuer installieren.
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
".venv\Scripts\python.exe" run.py
pause

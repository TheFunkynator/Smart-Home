"""Startet das Dashboard und hält es aktuell. Liest die Einstellungen aus der Datei .env.

Aufruf (aus dem Projektordner):  python run.py

Dieses Programm ist nur ein Aufpasser: Es holt beim Start die neueste Version von GitHub,
startet das eigentliche Dashboard und startet es neu, wenn
  * das Dashboard nach einem Update um einen Neustart bittet (Exit-Code 75), oder
  * es abstürzt (nach einer Minute Pause, mit erneuter Update-Suche).
Beenden mit Strg+C oder indem man das Fenster schließt.
"""

import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
RESTART_EXIT_CODE = 75  # muss zu app/main.py passen
CRASH_RETRY_S = 60


def load_env(path: Path) -> bool:
    if not path.exists():
        return False
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())
    return True


def requirements_hash() -> str:
    path = PROJECT_DIR / "requirements.txt"
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""


def auto_update() -> None:
    """Holt die neueste Version von GitHub. Ein Fehler (z. B. kein Internet)
    verhindert den Start nicht, es läuft dann die vorhandene Version."""
    if os.environ.get("AUTO_UPDATE", "1").strip() == "0":
        return
    print("Suche nach Updates …")
    try:
        from app import updater

        token = os.environ.get("UPDATE_TOKEN", "").strip() or None
        changed = updater.update(
            PROJECT_DIR,
            url=os.environ.get("UPDATE_URL", "").strip() or updater.default_url(token),
            token=token,
        )
    except Exception as err:  # bewusst breit: der Start darf nie am Update scheitern
        if getattr(err, "code", None) in (401, 403, 404):
            print(
                "Update nicht möglich: GitHub verweigert den Zugriff. Das Repository ist wohl "
                "privat. Es muss öffentlich sein oder in .env muss UPDATE_TOKEN stehen."
            )
        else:
            print(f"Update nicht möglich ({err}).")
        print("Es wird die vorhandene Version gestartet.")
        return

    if changed:
        print(f"Aktualisiert: {len(changed)} Datei(en).")
    else:
        print("Das Programm ist auf dem neuesten Stand.")


def install_requirements_if_changed(installed_hash: str) -> str:
    """Installiert neue Programmteile, wenn sich requirements.txt geändert hat.
    Gibt den Hash der installierten Version zurück."""
    current = requirements_hash()
    if current == installed_hash:
        return installed_hash
    print("Installiere neue Programmteile …")
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt"],
        check=False,
    )
    return current if result.returncode == 0 else installed_hash


def main() -> int:
    os.chdir(PROJECT_DIR)  # damit relative Pfade (data/…) stimmen
    if not load_env(PROJECT_DIR / ".env"):
        print("Die Datei .env fehlt.")
        print("Kopiere .env.example nach .env und trage deine Daten ein.")
        input("Mit Enter beenden …")
        return 1

    os.environ["SMART_HOME_SUPERVISED"] = "1"  # das Dashboard darf sich dann neu starten lassen
    installed_hash = requirements_hash()  # start.bat hat diese Version installiert
    command = [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

    try:
        while True:
            auto_update()
            installed_hash = install_requirements_if_changed(installed_hash)

            code = subprocess.call(command)
            if code == 0:
                return 0
            if code == RESTART_EXIT_CODE:
                print("Neue Version geladen, das Dashboard startet neu …")
                continue
            print(f"Das Dashboard wurde unerwartet beendet (Code {code}).")
            print(f"Neuer Versuch in {CRASH_RETRY_S} Sekunden, vorher wird nach einem Update gesucht.")
            time.sleep(CRASH_RETRY_S)
    except KeyboardInterrupt:
        print("Beendet.")
        return 0


if __name__ == "__main__":
    sys.exit(main())

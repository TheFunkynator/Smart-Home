"""Startet das Dashboard. Liest die Einstellungen aus der Datei .env.

Aufruf (aus dem Projektordner):  python run.py
"""

import os
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent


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


def auto_update() -> None:
    """Holt beim Start die neueste Version von GitHub. Ein Fehler (z. B. kein Internet)
    verhindert den Start nicht, es läuft dann die vorhandene Version."""
    if os.environ.get("AUTO_UPDATE", "1").strip() == "0":
        return
    print("Suche nach Updates …")
    try:
        from app import updater

        changed = updater.update(
            PROJECT_DIR,
            url=os.environ.get("UPDATE_URL", "").strip() or updater.DEFAULT_URL,
            token=os.environ.get("UPDATE_TOKEN", "").strip() or None,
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

    if not changed:
        print("Das Programm ist auf dem neuesten Stand.")
        return
    print(f"Aktualisiert: {len(changed)} Datei(en).")
    if "requirements.txt" in changed:
        print("Installiere neue Programmteile …")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt"],
            check=False,
        )


def main() -> int:
    os.chdir(PROJECT_DIR)  # damit relative Pfade (data/…) stimmen
    if not load_env(PROJECT_DIR / ".env"):
        print("Die Datei .env fehlt.")
        print("Kopiere .env.example nach .env und trage deine Daten ein.")
        input("Mit Enter beenden …")
        return 1

    auto_update()

    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000)
    return 0


if __name__ == "__main__":
    sys.exit(main())

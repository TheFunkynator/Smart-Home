"""Startet das Dashboard. Liest die Einstellungen aus der Datei .env.

Aufruf (aus dem Projektordner):  python run.py
"""

import os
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


def main() -> int:
    os.chdir(PROJECT_DIR)  # damit relative Pfade (data/…) stimmen
    if not load_env(PROJECT_DIR / ".env"):
        print("Die Datei .env fehlt.")
        print("Kopiere .env.example nach .env und trage deine Daten ein.")
        input("Mit Enter beenden …")
        return 1

    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000)
    return 0


if __name__ == "__main__":
    sys.exit(main())

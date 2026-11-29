"""Selbst-Aktualisierung: lädt die neueste Version von GitHub und ersetzt die Programmdateien.

Nie angefasst werden: .env, der Ordner data (Messwerte), .venv und alle .bat-Dateien
(eine laufende .bat-Datei darf nicht ersetzt werden).
"""

import io
import os
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

BRANCH = "claude/tapo-sensors-dashboard-09mvk8"
# Normale Download-Adresse: für öffentliche Repositories ohne Anmeldung und ohne
# das Abfrage-Limit der GitHub-Schnittstelle (wichtig bei häufigen Prüfungen).
ARCHIVE_URL = f"https://github.com/TheFunkynator/Smart-Home/archive/refs/heads/{BRANCH}.zip"
# Schnittstelle: nötig für private Repositories (mit UPDATE_TOKEN).
API_URL = f"https://api.github.com/repos/TheFunkynator/Smart-Home/zipball/{BRANCH}"
DEFAULT_URL = ARCHIVE_URL


def default_url(token: str | None) -> str:
    return API_URL if token else ARCHIVE_URL


PROTECTED_TOP_LEVEL = {".env", "data", ".venv", ".git"}
PROTECTED_SUFFIXES = {".bat", ".cmd"}


def _download(url: str, token: str | None, timeout: float) -> bytes:
    headers = {"User-Agent": "smart-home-updater"}
    if urllib.parse.urlparse(url).hostname == "api.github.com":
        headers["Accept"] = "application/vnd.github+json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def apply_zip(data: bytes, target: Path) -> list[str]:
    """Schreibt geänderte und neue Dateien aus der ZIP-Datei nach `target`.

    Gibt die Pfade (mit /) der tatsächlich geänderten Dateien zurück.
    """
    changed: list[str] = []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = [i for i in archive.infolist() if not i.is_dir()]
        if not files:
            raise ValueError("Die heruntergeladene Datei ist leer.")
        prefix = files[0].filename.split("/", 1)[0] + "/"

        for info in files:
            if not info.filename.startswith(prefix):
                continue
            rel = PurePosixPath(info.filename[len(prefix):])
            parts = rel.parts
            if not parts or rel.is_absolute() or ".." in parts:
                continue
            if parts[0] in PROTECTED_TOP_LEVEL or "__pycache__" in parts:
                continue
            if rel.suffix.lower() in PROTECTED_SUFFIXES:
                continue

            content = archive.read(info)
            destination = target.joinpath(*parts)
            if destination.is_file() and destination.read_bytes() == content:
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            temp = destination.with_name(destination.name + ".new")
            temp.write_bytes(content)
            os.replace(temp, destination)
            changed.append(rel.as_posix())
    return changed


def needs_restart(changed: list[str]) -> bool:
    """Brauchen die geänderten Dateien einen Neustart? Python-Code und Abhängigkeiten ja,
    Webseite, Messwerte (seed/) und Dokumentation werden ohne Neustart wirksam."""
    return any(
        (path.endswith(".py") and not path.startswith("tests/")) or path == "requirements.txt"
        for path in changed
    )


def touches_seed_data(changed: list[str]) -> bool:
    """Wurden mitgelieferte Messwerte (Ordner seed/) geändert?"""
    return any(path.startswith("seed/") for path in changed)


def update(
    target: Path,
    url: str = DEFAULT_URL,
    token: str | None = None,
    timeout: float = 20,
) -> list[str]:
    """Lädt die neueste Version und wendet sie an. Gibt die geänderten Dateien zurück."""
    return apply_zip(_download(url, token, timeout), target)

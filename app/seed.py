"""Mitgelieferte Messwerte (Tapo-Exporte) einmalig in die Datenbank übernehmen.

Im Ordner seed/ liegen CSV-Dateien im Format der Tapo-App und eine Datei sensors.json,
die jede Datei dem Namen eines Sensors zuordnet:

    {"feuchte-ecke-unten.csv": "feuchte Ecke unten"}

Der Sensor wird über seinen Namen in der Tapo-App gefunden. Er muss dafür schon einmal
vom Hub abgefragt worden sein, sonst wird es bei der nächsten Abfrage erneut versucht.
Jede Datei wird nur einmal übernommen (Prüfsumme). Vorhandene Werte werden nie überschrieben.
"""

import hashlib
import json
import logging
from pathlib import Path

from app import importer, storage

log = logging.getLogger(__name__)

SEED_DIR = Path(__file__).resolve().parent.parent / "seed"


def apply_seeds(db_path: str, tz_name: str, seed_dir: Path = SEED_DIR) -> int:
    """Gibt die Zahl neu gespeicherter Werte zurück."""
    manifest = seed_dir / "sensors.json"
    if not manifest.is_file():
        return 0
    try:
        mapping = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        log.warning("seed/sensors.json konnte nicht gelesen werden: %s", err)
        return 0

    added_total = 0
    for filename, nickname in mapping.items():
        if Path(filename).name != filename:
            log.warning("Ungültiger Dateiname in seed/sensors.json: %s", filename)
            continue
        path = seed_dir / filename
        if not path.is_file():
            log.warning("Mitgelieferte Datei fehlt: %s", filename)
            continue

        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if storage.seed_done(db_path, filename, digest):
            continue

        device_id = storage.device_id_by_nickname(db_path, nickname)
        if device_id is None:
            log.info("Sensor „%s“ ist noch nicht bekannt, %s folgt später", nickname, filename)
            continue

        try:
            rows = importer.parse_export(data.decode("utf-8-sig"), tz_name)
            summary = storage.import_history(db_path, device_id, rows)
        except (importer.CsvImportError, storage.ImportRejected, UnicodeDecodeError) as err:
            log.warning("%s wurde nicht übernommen: %s", filename, err)
            continue

        storage.mark_seed_done(db_path, filename, digest)
        added_total += summary.added
        log.info(
            "%s: %d neue Werte für „%s“ übernommen (%d schon vorhanden)",
            filename,
            summary.added,
            summary.nickname,
            summary.parsed - summary.added,
        )
    return added_total

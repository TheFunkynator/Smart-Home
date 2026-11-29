"""Web-Dashboard für die Tapo-Sensoren.

Start (aus dem Projektverzeichnis):
    uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

import asyncio
import hashlib
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import importer, seed, storage, updater
from app.config import Settings, load_settings
from app.sensors import HubPoller

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("smart-home")

PROJECT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).parent / "static"
MAX_IMPORT_BYTES = 20 * 1024 * 1024
RESTART_EXIT_CODE = 75  # run.py startet das Programm bei diesem Code neu
STARTED_AT = str(time.time())


async def _poll_forever(poller: HubPoller, settings: Settings) -> None:
    while True:
        try:
            result = await poller.poll()
            ts = int(time.time())
            storage.insert_readings(settings.db_path, ts, result.readings)
            storage.insert_history(settings.db_path, result.history)
            seed.apply_seeds(settings.db_path, settings.timezone)
            log.info(
                "%d aktuelle Werte, %d Verlaufswerte gespeichert",
                len(result.readings),
                len(result.history),
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Abfrage des Hubs fehlgeschlagen, neuer Versuch im nächsten Zyklus")
        await asyncio.sleep(settings.poll_interval_s)


async def _update_forever(settings: Settings) -> None:
    """Prüft regelmäßig auf eine neue Version. Bei neuem Programmcode beendet sich das
    Programm mit einem besonderen Code, worauf run.py es neu startet."""
    while True:
        await asyncio.sleep(settings.update_interval_s)
        try:
            changed = await run_in_threadpool(
                updater.update, PROJECT_DIR, settings.update_url, settings.update_token
            )
        except asyncio.CancelledError:
            raise
        except Exception as err:
            log.warning("Update-Prüfung fehlgeschlagen: %s", err)
            continue
        if not changed:
            continue
        log.info("Neue Version geladen (%d Datei(en))", len(changed))
        if updater.touches_seed_data(changed):
            # nicht bis zum nächsten stündlichen Abruf warten
            await run_in_threadpool(seed.apply_seeds, settings.db_path, settings.timezone)
        if not updater.needs_restart(changed):
            continue  # Webseite/Messwerte wirken ohne Neustart
        if os.environ.get("SMART_HOME_SUPERVISED") == "1":
            log.info("Starte neu, um die neue Version zu verwenden …")
            await asyncio.sleep(1)
            os._exit(RESTART_EXIT_CODE)
        log.warning("Neustart nötig, das Programm wurde aber nicht mit run.py gestartet.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    storage.init_db(settings.db_path)
    poller = HubPoller(settings.tapo_username, settings.tapo_password, settings.hub_ip)
    tasks = [asyncio.create_task(_poll_forever(poller, settings))]
    if settings.auto_update:
        tasks.append(asyncio.create_task(_update_forever(settings)))
    app.state.settings = settings
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()


app = FastAPI(title="Smart Home – Sensoren", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/version")
def version() -> dict:
    """Kennung der laufenden Version. Ändert sie sich, lädt sich die Webseite neu."""
    digest = hashlib.sha1(STARTED_AT.encode())
    for name in ("index.html", "manifest.webmanifest"):
        digest.update((STATIC_DIR / name).read_bytes())
    return {"version": digest.hexdigest()[:12]}


@app.get("/api/sensors")
def sensors() -> dict:
    settings: Settings = app.state.settings
    now = int(time.time())
    return {
        "sensors": [
            {
                "device_id": r.device_id,
                "nickname": r.nickname,
                "temperature": r.temperature,
                "humidity": r.humidity,
                "online": r.online,
                "updated_at": r.ts,
                "age_s": now - r.ts,
            }
            for r in storage.latest_readings(settings.db_path)
        ],
    }


@app.get("/api/history")
def history(hours: int = Query(24, ge=1, le=24 * 365 * 20)) -> dict:
    settings: Settings = app.state.settings
    now = int(time.time())
    since = now - hours * 3600
    # Gemittelt wird nach dem Zeitraum, für den es tatsächlich Daten gibt
    first = storage.earliest_ts(settings.db_path)
    span = min(hours * 3600, now - first) if first is not None else hours * 3600
    bucket = storage.choose_bucket(span)
    return {
        "hours": hours,
        "bucket_s": bucket,
        "sensors": storage.history(settings.db_path, since, bucket_s=bucket),
    }


@app.post("/api/import")
async def import_export_file(request: Request, device_id: str = Query(..., min_length=1)) -> dict:
    """Importiert eine CSV-Exportdatei der Tapo-App (Datei als Text im Body)."""
    settings: Settings = app.state.settings
    body = await request.body()
    if len(body) > MAX_IMPORT_BYTES:
        raise HTTPException(413, "Die Datei ist zu groß (maximal 20 MB).")
    try:
        text = body.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "Die Datei konnte nicht als Text gelesen werden.")

    def run() -> storage.ImportSummary:
        rows = importer.parse_export(text, settings.timezone)
        return storage.import_history(settings.db_path, device_id, rows)

    try:
        summary = await run_in_threadpool(run)
    except (importer.CsvImportError, storage.ImportRejected) as err:
        raise HTTPException(400, str(err))
    return {
        "nickname": summary.nickname,
        "parsed": summary.parsed,
        "added": summary.added,
        "skipped": summary.parsed - summary.added,
        "first_ts": summary.first_ts,
        "last_ts": summary.last_ts,
        "overlap": summary.overlap,
        "mean_diff": summary.mean_diff,
    }

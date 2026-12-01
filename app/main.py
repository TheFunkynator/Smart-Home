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
from pydantic import BaseModel, Field

from app import analysis, importer, seed, storage, updater, weather
from app.config import Settings, load_settings
from app.sensors import HubPoller

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("smart-home")

PROJECT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).parent / "static"
MAX_IMPORT_BYTES = 20 * 1024 * 1024
RESTART_EXIT_CODE = 75  # run.py startet das Programm bei diesem Code neu
STARTED_AT = str(time.time())
WEATHER_INTERVAL_S = 3600  # stündlich, damit die Anzeige „Draußen“ aktuell bleibt
OUTDOOR_MAX_AGE_S = 6 * 3600  # ältere Wetterwerte werden nicht mehr als aktuell gezeigt


async def _poll_forever(poller: HubPoller, settings: Settings, wakeup: asyncio.Event) -> None:
    while True:
        try:
            result = await poller.poll()
            ts = int(time.time())
            # Datenbankzugriffe in einem Thread, damit die Webseite währenddessen nicht stockt
            await run_in_threadpool(storage.insert_readings, settings.db_path, ts, result.readings)
            await run_in_threadpool(storage.insert_history, settings.db_path, result.history)
            if await run_in_threadpool(seed.apply_seeds, settings.db_path, settings.timezone):
                wakeup.set()  # ältere Messwerte -> Wetter dafür nachholen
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


async def _update_forever(settings: Settings, wakeup: asyncio.Event) -> None:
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
            if await run_in_threadpool(seed.apply_seeds, settings.db_path, settings.timezone):
                wakeup.set()
        if not updater.needs_restart(changed):
            continue  # Webseite/Messwerte wirken ohne Neustart
        if os.environ.get("SMART_HOME_SUPERVISED") == "1":
            log.info("Starte neu, um die neue Version zu verwenden …")
            await asyncio.sleep(1)
            os._exit(RESTART_EXIT_CODE)
        log.warning("Neustart nötig, das Programm wurde aber nicht mit run.py gestartet.")


async def _weather_forever(settings: Settings, wakeup: asyncio.Event) -> None:
    """Holt Wetterdaten für den Standort (alle paar Stunden und sofort nach Änderungen)."""
    while True:
        place = weather.get_location(settings.db_path)
        if place:
            try:
                stored = await run_in_threadpool(weather.sync, settings.db_path, place)
                weather.record_status(settings.db_path, True, f"{stored} Stunden aktualisiert")
                log.info("Wetter für %s: %d Stunden aktualisiert", place.name, stored)
            except asyncio.CancelledError:
                raise
            except weather.WeatherError as err:
                weather.record_status(settings.db_path, False, str(err))
                log.warning("Wetterabruf fehlgeschlagen: %s", err)
            except Exception:
                weather.record_status(settings.db_path, False, "Unerwarteter Fehler beim Wetterabruf.")
                log.exception("Wetterabruf fehlgeschlagen")
        try:
            await asyncio.wait_for(wakeup.wait(), timeout=WEATHER_INTERVAL_S)
        except asyncio.TimeoutError:
            pass
        wakeup.clear()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    storage.init_db(settings.db_path)
    poller = HubPoller(settings.tapo_username, settings.tapo_password, settings.hub_ip)
    wakeup = asyncio.Event()
    tasks = [
        asyncio.create_task(_poll_forever(poller, settings, wakeup)),
        asyncio.create_task(_weather_forever(settings, wakeup)),
    ]
    if settings.auto_update:
        tasks.append(asyncio.create_task(_update_forever(settings, wakeup)))
    app.state.settings = settings
    app.state.weather_wakeup = wakeup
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


@app.get("/analyse")
def analyse_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "analyse.html")


@app.get("/api/version")
def version() -> dict:
    """Kennung der laufenden Version. Ändert sie sich, lädt sich die Webseite neu."""
    digest = hashlib.sha1(STARTED_AT.encode())
    for path in sorted(STATIC_DIR.iterdir()):
        if path.is_file():
            digest.update(path.name.encode())
            digest.update(path.read_bytes())
    return {"version": digest.hexdigest()[:12]}


@app.get("/api/sensors")
def sensors() -> dict:
    settings: Settings = app.state.settings
    now = int(time.time())
    w = storage.latest_weather(settings.db_path, now)
    return {
        "outdoor": {
            "ts": w.ts, "temperature": w.temperature, "humidity": w.humidity,
            "precipitation": w.precipitation, "wind": w.wind,
        } if w and now - w.ts <= OUTDOOR_MAX_AGE_S else None,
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


# ---------------------------------------------------------------------------
# Standort, Wetter und Auswertung

class LocationIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)


def _location_info(db_path: str) -> dict:
    place = weather.get_location(db_path)
    span = storage.weather_span(db_path)
    return {
        "location": {"name": place.name, "lat": place.lat, "lon": place.lon} if place else None,
        "status": weather.get_status(db_path),
        "weather": {"from": span[0], "to": span[1], "hours": span[2]} if span else None,
    }


@app.get("/api/location")
def get_location() -> dict:
    return _location_info(app.state.settings.db_path)


@app.get("/api/geocode")
async def geocode(q: str = Query(..., min_length=2, max_length=100)) -> dict:
    try:
        places = await run_in_threadpool(weather.search_places, q)
    except weather.WeatherError as err:
        raise HTTPException(502, str(err))
    return {"places": [{"name": p.name, "lat": p.lat, "lon": p.lon} for p in places]}


@app.post("/api/location")
def set_location(body: LocationIn) -> dict:
    """Speichert den Standort (auf 0,01 Grad gerundet) und stößt den Wetterabruf an."""
    db_path = app.state.settings.db_path
    place = weather.Place(body.name.strip(), round(body.lat, 2), round(body.lon, 2))
    if weather.get_location(db_path) != place:
        storage.clear_weather(db_path)  # Daten eines anderen Ortes dürfen nicht stehen bleiben
        weather.set_location(db_path, place)
    weather.record_status(db_path, True, "Wetterdaten werden geladen …")
    app.state.weather_wakeup.set()
    return _location_info(db_path)


@app.get("/api/analysis")
def get_analysis(device_id: str | None = None) -> dict:
    settings: Settings = app.state.settings
    readings = storage.hourly_readings(settings.db_path)
    sensors_list = [
        {"device_id": k, "nickname": v["nickname"], "is_reference": analysis.is_reference(v["nickname"])}
        for k, v in sorted(readings.items(), key=lambda kv: kv[1]["nickname"])
    ]
    info = _location_info(settings.db_path)
    if not readings:
        return {**info, "sensors": [], "report": None}
    if device_id is None:
        device_id = next(
            (s["device_id"] for s in sensors_list if "oben" in s["nickname"].lower()),
            next((s["device_id"] for s in sensors_list if not s["is_reference"]), sensors_list[0]["device_id"]),
        )
    if device_id not in readings:
        raise HTTPException(404, "Unbekannter Sensor.")
    rows = storage.weather_rows(settings.db_path)
    report = analysis.build_report(readings, rows, device_id, settings.timezone)
    return {**info, "sensors": sensors_list, "device_id": device_id, "report": report}

"""Web-Dashboard für die Tapo-Sensoren.

Start (aus dem Projektverzeichnis):
    uvicorn app.main:app --host 0.0.0.0 --port 8000
"""

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import storage
from app.config import Settings, load_settings
from app.sensors import HubPoller

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("smart-home")

STATIC_DIR = Path(__file__).parent / "static"


async def _poll_forever(poller: HubPoller, settings: Settings) -> None:
    while True:
        try:
            result = await poller.poll()
            ts = int(time.time())
            storage.insert_readings(settings.db_path, ts, result.readings)
            storage.insert_history(settings.db_path, result.history)
            storage.prune(settings.db_path, settings.retention_days)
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


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = load_settings()
    storage.init_db(settings.db_path)
    poller = HubPoller(settings.tapo_username, settings.tapo_password, settings.hub_ip)
    task = asyncio.create_task(_poll_forever(poller, settings))
    app.state.settings = settings
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(title="Smart Home – Sensoren", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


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
def history(hours: int = Query(24, ge=1, le=24 * 90)) -> dict:
    settings: Settings = app.state.settings
    since = int(time.time()) - hours * 3600
    return {"hours": hours, "sensors": storage.history(settings.db_path, since)}

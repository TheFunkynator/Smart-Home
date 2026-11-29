"""Wetterdaten für den Standort der Wohnung von Open-Meteo (https://open-meteo.com, CC BY 4.0).

Der Standort wird nur lokal in der Datenbank gespeichert und auf 0,01 Grad (rund 1 km)
gerundet. Das Wetter-Raster des Dienstes ist ohnehin gröber (rund 10 km).
"""

import json
import logging
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone

from app import storage
from app.storage import WeatherRow

log = logging.getLogger(__name__)

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY = "temperature_2m,relative_humidity_2m,dew_point_2m,precipitation,wind_speed_10m,cloud_cover"
LOCATION_KEY = "location"
STATUS_KEY = "weather_status"


class WeatherError(Exception):
    """Der Wetterdienst konnte nicht abgefragt werden. Die Meldung ist für Anwender gedacht."""


@dataclass(frozen=True)
class Place:
    name: str  # z. B. "Münster, Nordrhein-Westfalen, Deutschland"
    lat: float
    lon: float


def _contexts() -> list[ssl.SSLContext]:
    """Zertifikatslisten zum Prüfen der HTTPS-Verbindung: zuerst die mitgelieferte aktuelle Liste
    (certifi), danach die des Systems. Unter Windows scheitert die Systemliste manchmal an
    abgelaufenen Zertifikaten in der Kette („certificate has expired“)."""
    contexts = []
    try:
        import certifi

        contexts.append(ssl.create_default_context(cafile=certifi.where()))
    except Exception:  # certifi fehlt oder ist defekt: dann bleibt die Systemliste
        pass
    contexts.append(ssl.create_default_context())
    return contexts


def _get_json(url: str, params: dict, timeout: float = 30) -> dict:
    request = urllib.request.Request(
        f"{url}?{urllib.parse.urlencode(params)}", headers={"User-Agent": "smart-home-dashboard"}
    )
    last_error: Exception | None = None
    for context in _contexts():
        try:
            with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
                return json.load(response)
        except urllib.error.HTTPError as err:
            reason = ""
            try:
                reason = json.load(err).get("reason", "")
            except (ValueError, OSError):
                pass
            if err.code == 429:
                raise WeatherError("Das Tageslimit des Wetterdienstes ist erreicht. Später erneut versuchen.") from err
            raise WeatherError(f"Wetterdienst meldet Fehler {err.code}. {reason}".strip()) from err
        except urllib.error.URLError as err:
            last_error = err
            if isinstance(err.reason, ssl.SSLError):
                continue  # Zertifikat nicht prüfbar: mit der nächsten Liste versuchen
            break
        except (TimeoutError, ValueError, OSError) as err:
            last_error = err
            break
    if isinstance(getattr(last_error, "reason", None), ssl.SSLError):
        raise WeatherError(
            "Das Sicherheitszertifikat des Wetterdienstes konnte nicht geprüft werden. "
            "Bitte Datum und Uhrzeit des PCs kontrollieren."
        ) from last_error
    raise WeatherError(f"Wetterdienst nicht erreichbar ({last_error}).") from last_error


def _search(query: str, country: str | None) -> list[Place]:
    params = {"name": query, "count": 6, "language": "de", "format": "json"}
    if country:
        params["countryCode"] = country
    places = []
    for item in _get_json(GEOCODE_URL, params).get("results") or []:
        parts = [item.get("name"), item.get("admin1"), item.get("country")]
        label = ", ".join(str(part) for part in parts if part)
        places.append(Place(name=label, lat=round(float(item["latitude"]), 2), lon=round(float(item["longitude"]), 2)))
    return places


def search_places(query: str) -> list[Place]:
    """Sucht Orte nach Namen, zuerst in Deutschland, sonst weltweit.

    Reine Postleitzahlen findet der Dienst nicht zuverlässig (eine Zahl wird sonst einem Ort im
    Ausland zugeordnet), deshalb wird dann um den Ortsnamen gebeten.
    """
    query = query.strip()
    if len(query) < 2:
        return []
    if query.replace(" ", "").isdigit():
        raise WeatherError(
            "Postleitzahlen findet die Ortssuche nicht zuverlässig. Bitte den Ortsnamen eingeben, z. B. „Freiburg“."
        )
    return _search(query, "DE") or _search(query, None)


def _at(values: list | None, index: int) -> float | None:
    if not values or index >= len(values) or values[index] is None:
        return None
    return float(values[index])


def parse_hourly(data: dict) -> list[WeatherRow]:
    """Wandelt die Antwort von Open-Meteo (timeformat=unixtime) in Stundenwerte um.
    Stunden ohne Temperatur werden übersprungen."""
    hourly = data.get("hourly") or {}
    rows = []
    for i, ts in enumerate(hourly.get("time") or []):
        temperature = _at(hourly.get("temperature_2m"), i)
        if temperature is None:
            continue
        rows.append(
            WeatherRow(
                ts=int(ts),
                temperature=temperature,
                humidity=_at(hourly.get("relative_humidity_2m"), i),
                dew_point=_at(hourly.get("dew_point_2m"), i),
                precipitation=_at(hourly.get("precipitation"), i),
                wind=_at(hourly.get("wind_speed_10m"), i),
                cloud=_at(hourly.get("cloud_cover"), i),
            )
        )
    return rows


def _common(place: Place) -> dict:
    return {"latitude": place.lat, "longitude": place.lon, "hourly": HOURLY, "timeformat": "unixtime", "timezone": "UTC"}


def fetch_archive(place: Place, start: date, end: date) -> list[WeatherRow]:
    params = _common(place) | {"start_date": start.isoformat(), "end_date": end.isoformat()}
    return parse_hourly(_get_json(ARCHIVE_URL, params))


def fetch_recent(place: Place, now: int) -> list[WeatherRow]:
    """Die letzten Tage inklusive heute. Das Archiv hinkt einige Tage hinterher."""
    params = _common(place) | {"past_days": 7, "forecast_days": 1}
    return [row for row in parse_hourly(_get_json(FORECAST_URL, params)) if row.ts < now]  # keine Vorhersage


def get_location(db_path: str) -> Place | None:
    raw = storage.get_setting(db_path, LOCATION_KEY)
    if not raw:
        return None
    try:
        return Place(**json.loads(raw))
    except (TypeError, ValueError):
        return None


def set_location(db_path: str, place: Place) -> None:
    storage.set_setting(db_path, LOCATION_KEY, json.dumps(asdict(place)))


def _utc_date(ts: int) -> date:
    return datetime.fromtimestamp(ts, timezone.utc).date()


def sync(db_path: str, place: Place, now: int | None = None) -> int:
    """Holt fehlende Wetterdaten. Gibt die Zahl gespeicherter Stunden zurück.

    Beim ersten Mal ab dem ersten Sensorwert, danach nur die letzten Tage. Kommen später
    ältere Sensorwerte dazu (mitgelieferte Messwerte), wird nachgeholt.
    """
    now = int(time.time()) if now is None else now
    today = _utc_date(now)
    first_reading = storage.earliest_ts(db_path)
    span = storage.weather_span(db_path)

    start = _utc_date(first_reading) if first_reading is not None else today - timedelta(days=7)
    if span and first_reading is not None and first_reading >= span[0] - 2 * 86400:
        start = max(start, _utc_date(span[1]) - timedelta(days=10))  # nur den jüngsten Teil auffrischen

    errors: list[str] = []
    stored = 0
    try:
        recent = fetch_recent(place, now)
        storage.insert_weather(db_path, recent)
        stored += len(recent)
    except WeatherError as err:
        errors.append(str(err))
    end = today - timedelta(days=1)
    if start <= end:
        try:
            archive = fetch_archive(place, start, end)  # überschreibt die Werte der Vorhersage-Daten
            storage.insert_weather(db_path, archive)
            stored += len(archive)
        except WeatherError as err:
            errors.append(str(err))

    if errors and not stored:
        raise WeatherError(errors[0])
    return stored


def record_status(db_path: str, ok: bool, message: str) -> None:
    storage.set_setting(db_path, STATUS_KEY, json.dumps({"at": int(time.time()), "ok": ok, "message": message}))


def get_status(db_path: str) -> dict | None:
    raw = storage.get_setting(db_path, STATUS_KEY)
    return json.loads(raw) if raw else None

"""Abfrage der Tapo-T310/T315-Sensoren über den H100-Hub."""

import logging
from dataclasses import dataclass
from datetime import timezone

from tapo import ApiClient
from tapo.responses import Status, T31XResult, TemperatureUnit

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Reading:
    """Aktueller Messwert."""

    device_id: str
    nickname: str
    temperature: float  # °C
    humidity: int  # %
    online: bool


@dataclass(frozen=True)
class HistoryPoint:
    """Gespeicherter Messwert aus dem Verlauf des Hubs (15-Minuten-Mittel)."""

    device_id: str
    nickname: str
    ts: int  # Unix-Zeit in Sekunden (UTC), Beginn des 15-Minuten-Intervalls
    temperature: float  # °C
    humidity: int  # %
    online: bool


@dataclass(frozen=True)
class PollResult:
    readings: list[Reading]
    history: list[HistoryPoint]


class HubPoller:
    """Hält die Verbindung zum Hub und liest alle Temperatur-/Feuchte-Sensoren aus.

    Die Verbindung wird wiederverwendet, damit nicht bei jeder Abfrage neu
    eingeloggt wird. Bei einem Fehler wird sie beim nächsten Aufruf neu aufgebaut.
    """

    def __init__(self, username: str, password: str, hub_ip: str) -> None:
        self._username = username
        self._password = password
        self._hub_ip = hub_ip
        self._hub = None

    async def _connect(self) -> None:
        client = ApiClient(self._username, self._password)
        self._hub = await client.h100(self._hub_ip)

    async def poll(self) -> PollResult:
        """Liest den aktuellen Stand aller Sensoren und deren Verlauf vom Hub.

        Der Hub speichert selbst die letzten 24 Stunden im 15-Minuten-Takt.
        Wird er einmal pro Stunde abgefragt, geht kein Zwischenwert verloren.
        """
        if self._hub is None:
            await self._connect()
        try:
            children = await self._hub.get_child_device_list()
            readings: list[Reading] = []
            history: list[HistoryPoint] = []
            for child in children:
                if not isinstance(child, T31XResult):
                    continue  # andere Gerätetypen am Hub ignorieren
                nickname = child.nickname or child.device_id[:8]
                online = child.status == Status.Online

                temperature = _to_celsius(child.current_temperature, child.temperature_unit)
                readings.append(
                    Reading(
                        device_id=child.device_id,
                        nickname=nickname,
                        temperature=round(temperature, 1),
                        humidity=int(child.current_humidity),
                        online=online,
                    )
                )

                try:
                    handler = await self._hub.t31x(device_id=child.device_id)
                    records = await handler.get_temperature_humidity_records()
                    for rec in records.records:
                        recorded = rec.recorded_at
                        if recorded.tzinfo is None:
                            recorded = recorded.replace(tzinfo=timezone.utc)
                        history.append(
                            HistoryPoint(
                                device_id=child.device_id,
                                nickname=nickname,
                                ts=int(recorded.timestamp()),
                                temperature=round(
                                    _to_celsius(rec.temperature, records.temperature_unit), 1
                                ),
                                humidity=int(rec.humidity),
                                online=online,
                            )
                        )
                except Exception:
                    # Ein Sensor ohne Verlauf soll die aktuellen Werte aller anderen nicht verhindern
                    log.exception("Verlauf von %s konnte nicht gelesen werden", nickname)
        except Exception:
            self._hub = None
            raise
        return PollResult(readings=readings, history=history)


def _to_celsius(value: float, unit: TemperatureUnit) -> float:
    if unit == TemperatureUnit.Fahrenheit:
        return (value - 32) * 5 / 9
    return value

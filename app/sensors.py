"""Abfrage der Tapo-T310/T315-Sensoren über den H100-Hub."""

import logging
from dataclasses import dataclass

from tapo import ApiClient
from tapo.responses import Status, T31XResult, TemperatureUnit

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Reading:
    device_id: str
    nickname: str
    temperature: float  # °C
    humidity: int  # %
    online: bool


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

    async def read_all(self) -> list[Reading]:
        if self._hub is None:
            await self._connect()
        try:
            children = await self._hub.get_child_device_list()
        except Exception:
            self._hub = None
            raise

        readings: list[Reading] = []
        for child in children:
            if not isinstance(child, T31XResult):
                continue  # andere Gerätetypen am Hub ignorieren
            temperature = child.current_temperature
            if child.temperature_unit == TemperatureUnit.Fahrenheit:
                temperature = (temperature - 32) * 5 / 9
            readings.append(
                Reading(
                    device_id=child.device_id,
                    nickname=child.nickname or child.device_id[:8],
                    temperature=round(temperature, 1),
                    humidity=int(child.current_humidity),
                    online=child.status == Status.Online,
                )
            )
        return readings

"""Konfiguration aus Umgebungsvariablen (siehe .env.example)."""

import os
from dataclasses import dataclass

from app.updater import default_url


@dataclass(frozen=True)
class Settings:
    tapo_username: str
    tapo_password: str
    hub_ip: str
    poll_interval_s: int
    db_path: str
    timezone: str  # Zeitzone der Tapo-App-Exporte (Ortszeit)
    auto_update: bool
    update_url: str
    update_token: str | None
    update_interval_s: int


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Umgebungsvariable {name} fehlt (siehe .env.example)")
    return value


def load_settings() -> Settings:
    update_token = os.environ.get("UPDATE_TOKEN", "").strip() or None
    return Settings(
        tapo_username=_required("TAPO_USERNAME"),
        tapo_password=_required("TAPO_PASSWORD"),
        hub_ip=_required("TAPO_HUB_IP"),
        poll_interval_s=int(os.environ.get("POLL_INTERVAL_S", "3600")),
        db_path=os.environ.get("DB_PATH", "data/readings.db"),
        timezone=os.environ.get("TIMEZONE", "Europe/Berlin").strip() or "Europe/Berlin",
        auto_update=os.environ.get("AUTO_UPDATE", "1").strip() != "0",
        update_url=os.environ.get("UPDATE_URL", "").strip() or default_url(update_token),
        update_token=update_token,
        update_interval_s=max(10, int(os.environ.get("UPDATE_INTERVAL_S", "60"))),
    )

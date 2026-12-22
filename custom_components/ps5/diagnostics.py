"""Diagnose-Download ohne Kopplungsschlüssel, Konto-ID, Adresse und MAC."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import REDACTED, async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .cloud import PSNData
from .const import (
    CONF_ACCOUNT_ID,
    CONF_ONLINE_ID,
    CONF_PSN_ACCOUNT_ID,
    CONF_PSN_NPSSO,
    CONF_PSN_TOKEN,
    CONF_REGIST_KEY,
    CONF_RP_KEY,
    CONF_WAKE_ENTITY,
)
from .coordinator import PS5ConfigEntry

TO_REDACT = {
    CONF_HOST,
    CONF_ACCOUNT_ID,
    CONF_ONLINE_ID,
    CONF_PSN_ACCOUNT_ID,
    CONF_PSN_NPSSO,
    CONF_PSN_TOKEN,
    CONF_REGIST_KEY,
    CONF_RP_KEY,
    "host_id",
}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: PS5ConfigEntry) -> dict[str, Any]:
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "wake_entity": bool(entry.options.get(CONF_WAKE_ENTITY)),
        "state": data.state if data else None,
        "transition": data.transition if data else None,
        "last_rest_mode_attempt": coordinator.last_rest_mode,
        "status": async_redact_data(asdict(data.status), TO_REDACT) if data and data.status else None,
        "profiles": _profiles(coordinator.psn.data if coordinator.psn else None, entry),
    }


def _profiles(cloud: PSNData | None, entry: PS5ConfigEntry) -> list[dict[str, Any]]:
    """Additional PSN profiles (#3): only what Sony shows or hides, never names or IDs."""
    result: list[dict[str, Any]] = []
    for sub in entry.subentries.values():
        data = cloud.profiles.get(str(sub.data.get(CONF_ACCOUNT_ID))) if cloud is not None else None
        result.append(
            {
                "title": REDACTED,
                "data": async_redact_data(dict(sub.data), TO_REDACT),
                "fetched": data is not None,
                "failed": data.failed if data else None,
                "hidden": sorted(data.hidden) if data else None,
                "platform": data.platform if data else None,
                "on_ps5": data.on_ps5 if data else None,
            }
        )
    return result

"""Gemeinsame Basis: ein Gerät je PS5 (über die MAC)."""

from __future__ import annotations

import re

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .cloud import PSNCoordinator, PSNData, PSNProfile
from .const import DOMAIN
from .coordinator import PS5Coordinator

_MAC = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")


_MANUFACTURER = "Sony Interactive Entertainment"


def _ps5_device(coordinator: PS5Coordinator) -> tuple[set[tuple[str, str]], set[tuple[str, str]], str, str | None]:
    """Identifiers, connections, name and firmware of the console's device."""
    entry = coordinator.config_entry
    mac = entry.unique_id or entry.entry_id
    status = coordinator.last_status
    # Only a real MAC as network connection (the entry_id would end up there otherwise)
    connections = {(dr.CONNECTION_NETWORK_MAC, mac)} if _MAC.match(mac) else set()
    return {(DOMAIN, mac)}, connections, entry.title, status.firmware if status else None


# Device infos are built in one call with keyword arguments only: Home Assistant 2026.12 turned DeviceInfo from a
# TypedDict into a dataclass and reports setting or unpacking it like a dict.
def ps5_device_info(coordinator: PS5Coordinator) -> DeviceInfo:
    identifiers, connections, name, firmware = _ps5_device(coordinator)
    return DeviceInfo(
        identifiers=identifiers,
        connections=connections,
        manufacturer=_MANUFACTURER,
        model="PlayStation 5",
        name=name,
        sw_version=firmware,
    )


def async_register_ps5_device(hass: HomeAssistant, coordinator: PS5Coordinator) -> str:
    """Create the console's device up front and return its registry ID."""
    identifiers, connections, name, firmware = _ps5_device(coordinator)
    return (
        dr.async_get(hass)
        .async_get_or_create(
            config_entry_id=coordinator.config_entry.entry_id,
            identifiers=identifiers,
            connections=connections,
            manufacturer=_MANUFACTURER,
            model="PlayStation 5",
            name=name,
            sw_version=firmware,
        )
        .id
    )


class PS5Entity(CoordinatorEntity[PS5Coordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: PS5Coordinator, key: str | None) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        mac = entry.unique_id or entry.entry_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{mac}_{key}" if key else mac
        self._attr_device_info = ps5_device_info(coordinator)


def profile_device_info(coordinator: PS5Coordinator, profile: PSNProfile) -> DeviceInfo:
    """An additional PSN profile (#3): a device of its own, connected via the console."""
    entry = coordinator.config_entry
    mac = entry.unique_id or entry.entry_id
    identifiers = {(DOMAIN, f"{mac}_psn_{profile.account_id}")}
    if coordinator.device_id:
        return DeviceInfo(
            identifiers=identifiers,
            manufacturer=_MANUFACTURER,
            model="PSN profile",
            name=profile.title,
            via_device_id=coordinator.device_id,
        )
    return DeviceInfo(identifiers=identifiers, manufacturer=_MANUFACTURER, model="PSN profile", name=profile.title)


def profile_unique_id(coordinator: PS5Coordinator, profile: PSNProfile, key: str) -> str:
    mac = coordinator.config_entry.unique_id or coordinator.config_entry.entry_id
    return f"{mac}_psn_{profile.account_id}_{key}"


class PSNEntity(CoordinatorEntity[PSNCoordinator]):
    """Wert aus der PSN-Cloud, am selben Gerät wie die lokalen Entitäten.

    With a profile (#3) the value belongs to that additional PSN profile and sits on its own device.
    """

    _attr_has_entity_name = True
    # Part of Sony's data the value comes from: a profile that hides it makes the entity unavailable
    _part: str | None = None

    def __init__(
        self, coordinator: PS5Coordinator, psn: PSNCoordinator, key: str, profile: PSNProfile | None = None
    ) -> None:
        super().__init__(psn)
        mac = coordinator.config_entry.unique_id or coordinator.config_entry.entry_id
        self._attr_translation_key = key
        self._account_id = profile.account_id if profile else None
        if profile is None:
            self._attr_unique_id = f"{mac}_psn_{key}"
            self._attr_device_info = ps5_device_info(coordinator)
        else:
            self._attr_unique_id = profile_unique_id(coordinator, profile, key)
            self._attr_device_info = profile_device_info(coordinator, profile)

    @property
    def _source(self) -> PSNData | None:
        data = self.coordinator.data
        if data is None or self._account_id is None:
            return data
        return data.profiles.get(self._account_id)

    @property
    def psn_data(self) -> PSNData:
        """This entity's account data (empty until the first answer)."""
        return self._source or PSNData()

    @property
    def available(self) -> bool:
        # Die erste Cloud-Abfrage läuft im Hintergrund: bis dahin gibt es noch keine Daten
        data = self._source
        return (
            super().available
            and data is not None
            and not data.failed
            and (self._part is None or self._part not in data.hidden)
        )

"""Gemeinsame Basis: ein Gerät je PS5 (über die MAC)."""

from __future__ import annotations

import re

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .cloud import PSNCoordinator, PSNData, PSNProfile
from .const import DOMAIN
from .coordinator import PS5Coordinator

_MAC = re.compile(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$")


def ps5_device_info(coordinator: PS5Coordinator) -> DeviceInfo:
    entry = coordinator.config_entry
    mac = entry.unique_id or entry.entry_id
    status = coordinator.last_status
    info = DeviceInfo(
        identifiers={(DOMAIN, mac)},
        manufacturer="Sony Interactive Entertainment",
        model="PlayStation 5",
        name=entry.title,
        sw_version=status.firmware if status else None,
    )
    if _MAC.match(mac):
        # Nur eine echte MAC als Netzwerkverbindung melden (sonst stünde die entry_id dort)
        info["connections"] = {(dr.CONNECTION_NETWORK_MAC, mac)}
    return info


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
    info = DeviceInfo(
        identifiers={(DOMAIN, f"{mac}_psn_{profile.account_id}")},
        manufacturer="Sony Interactive Entertainment",
        model="PSN profile",
        name=profile.title,
    )
    if coordinator.device_id:
        info["via_device_id"] = coordinator.device_id
    return info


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

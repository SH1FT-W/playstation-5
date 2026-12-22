"""PlayStation 5: lokal über DDP (Status, Aufwecken) und Remote Play (Kopplung, Ruhemodus) – ohne Cloud."""

from __future__ import annotations

from typing import Any

from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

from .cloud import PSNCoordinator, issue_id, profiles_of
from .const import CONF_PSN_TOKEN, DOMAIN, SUBENTRY_PROFILE
from .coordinator import PS5ConfigEntry, PS5Coordinator
from .entity import async_register_ps5_device
from .playtime import STORAGE_VERSION, PlayTimeTracker, async_remove_store, storage_key

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.IMAGE,
    Platform.MEDIA_PLAYER,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
]


def _profiles_state(entry: PS5ConfigEntry) -> dict[str, tuple[str, dict[str, Any]]]:
    """What a reload has to follow: the additional PSN profiles (subentries) with title and data."""
    return {
        sub.subentry_id: (sub.title, dict(sub.data))
        for sub in entry.subentries.values()
        if sub.subentry_type == SUBENTRY_PROFILE
    }


async def async_setup_entry(hass: HomeAssistant, entry: PS5ConfigEntry) -> bool:
    # One snapshot of the additional PSN profiles (#3) for everything below; a later change reloads
    loaded = _profiles_state(entry)
    profiles = profiles_of(entry)
    coordinator = PS5Coordinator(hass, entry)
    coordinator.profile_ids = set(loaded)
    # Kein Fehler, wenn die PS5 aus ist: dann ist sie eben „aus“
    await coordinator.async_config_entry_first_refresh()
    # The console's device up front: the profile devices (#3) on any platform point to it with via_device_id
    coordinator.device_id = async_register_ps5_device(hass, coordinator)
    if entry.data.get(CONF_PSN_TOKEN):
        coordinator.psn = PSNCoordinator(hass, entry, profiles)
        # Erste Cloud-Abfrage im Hintergrund: das Setup wartet nicht auf Sony (bis 30 s). Cloud weg oder
        # Token abgelaufen: nur die Cloud-Entitäten sind dann nicht verfügbar, der lokale Teil läuft weiter.
        entry.async_create_background_task(hass, coordinator.psn.async_refresh(), f"{DOMAIN}_psn_first_refresh")
    # After the PSN coordinator, so the first poll can already see the cloud part
    coordinator.playtime = PlayTimeTracker(hass, coordinator)
    await coordinator.playtime.async_load()
    # Play time of profiles removed while the entry was not loaded (disabled, setup failed): delete it now
    for subentry_id in coordinator.playtime.known_profiles - coordinator.profile_ids:
        await async_remove_store(hass, entry.entry_id, subentry_id)
    coordinator.playtime.known_profiles = set(coordinator.profile_ids)
    # Written before any profile store exists, so no profile store can be unknown here after a crash
    await coordinator.playtime.async_save()
    if coordinator.psn:
        for profile in profiles:
            tracker = PlayTimeTracker(hass, coordinator, profile)
            await tracker.async_load()
            coordinator.profile_playtime[profile.subentry_id] = tracker
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # New address or profiles added, changed or removed: reload. Not on every entry update, the PSN token is saved
    # there hourly. The config flow leaves the reload for a new address to this listener: Home Assistant reports a
    # flow that reloads an entry with an update listener itself (from 2026.12).
    host = entry.data[CONF_HOST]

    async def _async_update_listener(hass: HomeAssistant, entry: PS5ConfigEntry) -> None:
        if _profiles_state(entry) != loaded or entry.data[CONF_HOST] != host:
            hass.config_entries.async_schedule_reload(entry.entry_id)

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    if _profiles_state(entry) != loaded:
        # Changed while this setup ran, before the listener was there
        hass.config_entries.async_schedule_reload(entry.entry_id)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: PS5ConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    coordinator = entry.runtime_data
    # A removed profile (that is why the entry reloads): its play time goes with it, also when the cloud is off
    removed = coordinator.profile_ids - set(entry.subentries)
    for subentry_id, tracker in coordinator.profile_playtime.items():
        if subentry_id in removed:
            await tracker.async_remove()
        else:
            await tracker.async_unload()
    for subentry_id in removed - set(coordinator.profile_playtime):
        await async_remove_store(hass, entry.entry_id, subentry_id)
    # Removed IDs stay known: the next setup deletes their stores once more, after any write still running
    await coordinator.playtime.async_unload()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: PS5ConfigEntry) -> None:
    """Delete the PSN repair notice and the stored play time with the entry, also that of its profiles."""
    ir.async_delete_issue(hass, DOMAIN, issue_id(entry.entry_id))
    try:
        stored = await Store[dict[str, Any]](hass, STORAGE_VERSION, storage_key(entry.entry_id)).async_load() or {}
    except HomeAssistantError:  # e.g. written by a newer version: delete it all the same
        stored = {}
    known = {str(sid) for sid in stored.get("profiles") or []}
    for subentry_id in known | {profile.subentry_id for profile in profiles_of(entry)}:
        await async_remove_store(hass, entry.entry_id, subentry_id)
    await async_remove_store(hass, entry.entry_id)

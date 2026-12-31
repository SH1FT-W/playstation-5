"""Status (an / Ruhemodus / aus) und laufendes Spiel."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .cloud import PART_PRESENCE, PART_PROFILE, PART_TROPHIES, PSNCoordinator, PSNData, PSNProfile, live_profiles
from .coordinator import STATE_OFF, STATE_ON, STATE_REST, PS5ConfigEntry, PS5Coordinator
from .entity import PS5Entity, PSNEntity, profile_device_info, profile_unique_id
from .playtime import Period, PlayTimeTracker, games_minutes, minutes

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: PS5ConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    coordinator = entry.runtime_data
    entities: list[SensorEntity] = [PS5StatusSensor(coordinator), PS5GameSensor(coordinator)]
    tracker = coordinator.playtime
    entities += [
        PlayTimeSensor(coordinator, tracker, "playtime_today", week=False, in_game=False),
        PlayTimeSensor(coordinator, tracker, "playtime_week", week=True, in_game=False),
    ]
    if coordinator.psn:
        entities.append(PlayTimeSensor(coordinator, tracker, "playtime_game_today", week=False, in_game=True))
        entities += [PSNSensor(coordinator, coordinator.psn, d) for d in PSN_SENSORS]
        entities.append(PSNLatestTrophySensor(coordinator, coordinator.psn, "latest_trophy"))
        entities.append(PSNTokenExpirySensor(coordinator, coordinator.psn, "psn_token_expires"))
    async_add_entities(entities)
    if coordinator.psn:
        psn = coordinator.psn
        for profile in live_profiles(entry, psn.profiles):
            tracker = coordinator.profile_playtime[profile.subentry_id]
            async_add_entities(
                [
                    PSNProfileGameSensor(coordinator, psn, "game", profile),
                    *(PSNSensor(coordinator, psn, d, profile) for d in PSN_SENSORS),
                    PSNLatestTrophySensor(coordinator, psn, "latest_trophy", profile),
                    ProfilePlayTimeSensor(coordinator, tracker, "playtime_today", profile, week=False),
                    ProfilePlayTimeSensor(coordinator, tracker, "playtime_week", profile, week=True),
                ],
                config_subentry_id=profile.subentry_id,
            )


class PS5StatusSensor(PS5Entity, SensorEntity):
    _attr_device_class = SensorDeviceClass.ENUM

    def __init__(self, coordinator: PS5Coordinator) -> None:
        super().__init__(coordinator, "status")
        self._attr_options = [STATE_ON, STATE_REST, STATE_OFF]

    @property
    def native_value(self) -> str:
        return self.coordinator.data.state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"changing": self.coordinator.data.transition}


def cloud_game(coordinator: PS5Coordinator) -> dict[str, Any]:
    """Laufendes Spiel aus der PSN-Cloud, aber nur solange die PS5 lokal an ist (die PS5 meldet es selbst nicht)."""
    psn = coordinator.psn
    if not coordinator.data.is_on or psn is None or not psn.last_update_success or psn.data is None:
        return {}
    return psn.data.game if psn.data.playing_on_ps5 else {}


def active_player(coordinator: PS5Coordinator) -> tuple[str | None, dict[str, Any]]:
    """Online ID and game of whoever is playing: the console's account first, then the profiles in their order (#3).

    PSN does not say which PS5 a profile is on: like its "on this PS5" sensor, this only checks that the console is on.
    """
    psn = coordinator.psn
    if not coordinator.data.is_on or psn is None or not psn.last_update_success or psn.data is None:
        return None, {}
    if game := cloud_game(coordinator):
        return psn.data.profile.get("onlineId"), game
    for profile in psn.profiles:
        data = psn.data.profiles.get(profile.account_id)
        if data is not None and not data.failed and data.playing_on_ps5:
            return profile.title, data.game
    return None, {}


class PS5GameSensor(PS5Entity, SensorEntity):
    """Laufendes Spiel: lokal (falls die Konsole es meldet) oder aus der PSN-Cloud."""

    def __init__(self, coordinator: PS5Coordinator) -> None:
        super().__init__(coordinator, "game")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self.coordinator.psn:
            self.async_on_remove(self.coordinator.psn.async_add_listener(self.async_write_ha_state))

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.app_name or cloud_game(self.coordinator).get("titleName")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        game = cloud_game(self.coordinator)
        return {
            "title_id": self.coordinator.data.title_id or game.get("npTitleId"),
            "format": game.get("format"),
            "cover": game.get("conceptIconUrl") or game.get("npTitleIconUrl"),
        }


ONLINE_STATES = ["offline", "availabletoplay", "availabletocommunicate", "busy"]


@dataclass(frozen=True, kw_only=True)
class PSNSensorDescription(SensorEntityDescription):
    value_fn: Callable[[PSNData], StateType | datetime]
    # Part of Sony's data the value comes from (an additional profile may hide it)
    part: str


def _trophy(key: str) -> Callable[[PSNData], StateType | datetime]:
    return lambda d: (d.trophies.get("earnedTrophies") or {}).get(key)


def _online(d: PSNData) -> str | None:
    value = str(d.presence.get("availability") or "").lower().replace("unavailable", "offline")
    return value if value in ONLINE_STATES else None


def _expires(coordinator: PSNCoordinator) -> datetime | None:
    expires = coordinator.client.refresh_expires_at
    return dt_util.utc_from_timestamp(expires) if expires else None


PSN_SENSORS: tuple[PSNSensorDescription, ...] = (
    PSNSensorDescription(
        key="online_status",
        device_class=SensorDeviceClass.ENUM,
        options=ONLINE_STATES,
        value_fn=_online,
        part=PART_PRESENCE,
    ),
    PSNSensorDescription(
        key="last_online",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda d: (
            dt_util.parse_datetime(str(d.presence["lastAvailableDate"]))
            if d.presence.get("lastAvailableDate")
            else None
        ),
        part=PART_PRESENCE,
    ),
    PSNSensorDescription(
        key="trophy_level",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.trophies.get("trophyLevel"),
        part=PART_TROPHIES,
    ),
    PSNSensorDescription(
        key="trophy_progress",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda d: d.trophies.get("progress"),
        part=PART_TROPHIES,
    ),
    PSNSensorDescription(
        key="trophies_platinum", state_class=SensorStateClass.TOTAL, value_fn=_trophy("platinum"), part=PART_TROPHIES
    ),
    PSNSensorDescription(
        key="trophies_gold", state_class=SensorStateClass.TOTAL, value_fn=_trophy("gold"), part=PART_TROPHIES
    ),
    PSNSensorDescription(
        key="trophies_silver", state_class=SensorStateClass.TOTAL, value_fn=_trophy("silver"), part=PART_TROPHIES
    ),
    PSNSensorDescription(
        key="trophies_bronze", state_class=SensorStateClass.TOTAL, value_fn=_trophy("bronze"), part=PART_TROPHIES
    ),
    PSNSensorDescription(
        key="online_id",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda d: d.profile.get("onlineId"),
        part=PART_PROFILE,
    ),
)


class PSNSensor(PSNEntity, SensorEntity):
    entity_description: PSNSensorDescription

    def __init__(
        self,
        coordinator: PS5Coordinator,
        psn: PSNCoordinator,
        description: PSNSensorDescription,
        profile: PSNProfile | None = None,
    ) -> None:
        super().__init__(coordinator, psn, description.key, profile)
        self.entity_description = description
        self._part = description.part

    @property
    def native_value(self) -> StateType | datetime:
        return self.entity_description.value_fn(self.psn_data)


class PSNProfileGameSensor(PSNEntity, SensorEntity):
    """Game of an additional PSN profile (#3), wherever it plays: the platform is an attribute."""

    _part = PART_PRESENCE

    @property
    def native_value(self) -> str | None:
        return self.psn_data.game.get("titleName")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.psn_data
        game = data.game
        return {
            "title_id": game.get("npTitleId"),
            "format": game.get("format"),
            "cover": data.cover_url,
            "platform": data.platform,
        }


class PSNLatestTrophySensor(PSNEntity, SensorEntity):
    """Most recently earned trophy: its name as the state, details and icon as attributes (#2)."""

    _part = PART_TROPHIES

    @property
    def _trophy(self) -> dict[str, Any]:
        return self.psn_data.latest_trophy

    @property
    def native_value(self) -> str | None:
        name = self._trophy.get("name")
        return str(name)[:255] if name else None

    @property
    def entity_picture(self) -> str | None:
        return self._trophy.get("icon_url") or None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        trophy = self._trophy
        return {key: trophy.get(key) for key in ("description", "grade", "game", "icon_url", "earned_at", "rarity")}


class PSNTokenExpirySensor(PSNEntity, SensorEntity):
    """Wann das gespeicherte PSN-Erneuerungs-Token abläuft (dann neues NPSSO über die Reparatur)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        return True  # gerade bei abgelaufenem Token soll man das Datum sehen

    @property
    def native_value(self) -> datetime | None:
        return _expires(self.coordinator)


class PlayTimeSensor(PS5Entity, SensorEntity):
    """Minutes the console was on (or a game ran) today / this week, for limits in parent automations."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    # Counter that starts again at midnight / Monday: total with last_reset
    _attr_state_class = SensorStateClass.TOTAL
    _attr_suggested_display_precision = 0

    def __init__(
        self, coordinator: PS5Coordinator, tracker: PlayTimeTracker, key: str, *, week: bool, in_game: bool
    ) -> None:
        super().__init__(coordinator, key)
        self._tracker = tracker
        self._week = week
        self._in_game = in_game

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._tracker.async_add_listener(self.async_write_ha_state))

    def _handle_coordinator_update(self) -> None:
        """The tracker counts first and then updates this sensor, so the poll itself has nothing to write."""

    @property
    def _period(self) -> Period:
        return self._tracker.week if self._week else self._tracker.day

    @property
    def native_value(self) -> int:
        period = self._period
        return minutes(period.in_game if self._in_game else period.on)

    @property
    def last_reset(self) -> datetime:
        return dt_util.start_of_local_day(self._period.start)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        period = self._period
        attrs: dict[str, Any] = {"games": games_minutes(period.games)}
        if not self._in_game and self.coordinator.psn:
            attrs["in_game"] = minutes(period.in_game)
        return attrs


class ProfilePlayTimeSensor(PlayTimeSensor):
    """Play time of an additional PSN profile (#3) on this console, on the profile's device."""

    def __init__(
        self, coordinator: PS5Coordinator, tracker: PlayTimeTracker, key: str, profile: PSNProfile, *, week: bool
    ) -> None:
        super().__init__(coordinator, tracker, key, week=week, in_game=False)
        self._attr_unique_id = profile_unique_id(coordinator, profile, key)
        self._attr_device_info = profile_device_info(coordinator, profile)

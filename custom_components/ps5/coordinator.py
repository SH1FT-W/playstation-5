"""Fragt die PS5 alle 5 s per DDP ab. Keine Antwort heißt „aus“ (nicht „Fehler“)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import time
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, CONF_HOST, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_REGIST_KEY,
    CONF_RP_KEY,
    CONF_WAKE_ENTITY,
    DOMAIN,
    TRANSITION_SECONDS,
    UPDATE_INTERVAL,
    WAKE_ENTITY_TRANSITION_SECONDS,
)
from .protocol import PS5AuthError, PS5Error, PS5Status, async_get_status, async_standby, async_wakeup

if TYPE_CHECKING:
    from .cloud import PSNCoordinator
    from .playtime import PlayTimeTracker

_LOGGER = logging.getLogger(__name__)

type PS5ConfigEntry = ConfigEntry[PS5Coordinator]

# Ruhemodus nach einem Fehlschlag erneut versuchen (Sekunden zwischen den Versuchen)
RETRY_DELAYS: tuple[float, ...] = (20, 40, 60, 90)

# Wake entity (#4): the action that presses or starts it, by domain
WAKE_SERVICES = {"button": "press", "input_button": "press", "script": "turn_on"}

STATE_ON = "on"
STATE_REST = "rest"
STATE_OFF = "off"


@dataclass(frozen=True, slots=True)
class PS5Data:
    state: str  # on / rest / off
    status: PS5Status | None
    transition: bool = False  # Befehl gesendet, PS5 hat ihn noch nicht bestätigt

    @property
    def is_on(self) -> bool:
        return self.state == STATE_ON

    @property
    def app_name(self) -> str | None:
        return self.status.app_name if self.status and self.is_on else None

    @property
    def title_id(self) -> str | None:
        return self.status.title_id if self.status and self.is_on else None


class PS5Coordinator(DataUpdateCoordinator[PS5Data]):
    config_entry: PS5ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: PS5ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=UPDATE_INTERVAL)
        self._expected: tuple[str, float] | None = None
        self.last_status: PS5Status | None = None
        # Zuletzt wirklich gemessener Zustand (ohne Übergang), für die Ruhemodus-Wiederholung
        self.last_actual: str | None = None
        self._retry_task: asyncio.Task[None] | None = None
        # Pauses before the attempts still left for the current rest mode command
        self._retry_delays: list[float] = []
        # Result of the last rest mode attempt, for the diagnostics
        self.last_rest_mode: str | None = None
        # Optionaler Cloud-Teil (Spiel, Trophäen …), None = nicht eingerichtet
        self.psn: PSNCoordinator | None = None
        # Play time today / this week, set up in async_setup_entry
        self.playtime: PlayTimeTracker
        # Play time of the additional PSN profiles (#3) by subentry ID, only with the PSN cloud
        self.profile_playtime: dict[str, PlayTimeTracker] = {}
        # Additional profiles this setup started with, and the console's device (via device of the profiles)
        self.profile_ids: set[str] = set()
        self.device_id: str | None = None

    @property
    def host(self) -> str:
        return str(self.config_entry.data[CONF_HOST])

    async def _async_update_data(self) -> PS5Data:
        status = await async_get_status(self.host)
        if status is not None:
            self.last_status = status
        actual = STATE_OFF if status is None else STATE_ON if status.on else STATE_REST
        self.last_actual = actual
        if actual == STATE_REST:
            # Resting now (also from the controller): a pending attempt must not send it to sleep again later
            self._stop_retry()
        if self._expected is not None:
            expected, until = self._expected
            if actual == expected or (expected == STATE_REST and actual == STATE_OFF):
                self._expected = None
                if expected == STATE_REST:
                    self._stop_retry()
            elif time.monotonic() > until:
                self._expected = None
                if expected == STATE_REST and self._retry_delays:
                    _LOGGER.info("The PS5 took the rest mode command but stayed on, trying again")
                    self.last_rest_mode = "accepted, but the PS5 stayed on"
                    self._retry_delays[0] = 0  # it had the whole transition time already
                    self._start_retry()
                else:
                    _LOGGER.warning("The PS5 did not carry out the command (expected %s, is %s)", expected, actual)
            else:
                return PS5Data(state=expected, status=status or self.last_status, transition=True)
        # Rest mode not accepted yet: the console is on and Home Assistant says so, but it is still trying
        return PS5Data(state=actual, status=status, transition=self.retrying)

    @property
    def retrying(self) -> bool:
        """Läuft gerade eine Ruhemodus-Wiederholungskette im Hintergrund?"""
        return self._retry_task is not None and not self._retry_task.done()

    def _start_retry(self) -> None:
        self._retry_task = self.config_entry.async_create_background_task(
            self.hass, self._standby_retry(), f"{DOMAIN}_standby_retry"
        )

    def _stop_retry(self) -> None:
        self._retry_delays = []
        if self._retry_task is not None:
            self._retry_task.cancel()
            self._retry_task = None

    def _expect(self, state: str, seconds: float | None = None) -> None:
        self._expected = (state, time.monotonic() + (TRANSITION_SECONDS if seconds is None else seconds))
        current = self.data.status if self.data else self.last_status
        self.async_set_updated_data(PS5Data(state=state, status=current, transition=True))

    async def async_turn_on(self) -> None:
        # "On" wins over a pending rest mode retry, otherwise its next attempt would put the console to sleep again
        retrying = self.retrying
        self._stop_retry()
        if self.data and self.data.is_on:
            if retrying:
                self.async_set_updated_data(PS5Data(state=STATE_ON, status=self.data.status))
            return
        # Fully off (#4): the console does not answer and the network wake-up cannot reach it. With a wake entity
        # set in the options, that entity wakes it instead (for example over Bluetooth). Asked afresh, the last
        # poll may be 5 s old.
        wake_entity = self.config_entry.options.get(CONF_WAKE_ENTITY)
        if wake_entity and await async_get_status(self.host) is None:
            await self._async_press_wake_entity(str(wake_entity))
            self._expect(STATE_ON, WAKE_ENTITY_TRANSITION_SECONDS)
            return
        try:
            await async_wakeup(self.host, self.config_entry.data[CONF_REGIST_KEY])
        except OSError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        self._expect(STATE_ON)

    async def _async_press_wake_entity(self, entity_id: str) -> None:
        domain = entity_id.partition(".")[0]
        state = self.hass.states.get(entity_id)
        if domain not in WAKE_SERVICES or state is None or state.state == STATE_UNAVAILABLE:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="wake_entity_unavailable",
                translation_placeholders={"entity": entity_id},
            )
        await self.hass.services.async_call(domain, WAKE_SERVICES[domain], {ATTR_ENTITY_ID: entity_id}, blocking=True)

    async def async_turn_off(self) -> None:
        if self.data and not self.data.is_on:
            return
        # A chain still running from an earlier "off" ends here, so that two never send in parallel
        self._stop_retry()
        self._retry_delays = list(RETRY_DELAYS)
        try:
            accepted = await self._standby()
        except PS5AuthError as err:
            # Kopplung in der PS5 gelöscht → neu koppeln lassen
            self._stop_retry()
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="not_linked") from err
        if not accepted:
            # Belegt oder Verbindung abgebrochen (z. B. kurz nach dem Aufwachen): im Hintergrund nochmal.
            self._start_retry()
            self._show_still_on()

    async def _standby(self) -> bool:
        """Send the rest mode command once. True: the console took it, rest mode is shown and expected from now on."""
        data = self.config_entry.data
        try:
            await async_standby(self.host, data[CONF_REGIST_KEY], data[CONF_RP_KEY])
        except PS5Error as err:
            self.last_rest_mode = str(err)
            if isinstance(err, PS5AuthError):
                raise
            _LOGGER.info("Rest mode not accepted (%s), attempts left: %s", err, len(self._retry_delays))
            return False
        self.last_rest_mode = "accepted"
        self._expect(STATE_REST)
        return True

    def _show_still_on(self) -> None:
        """A failed attempt left the console on: show that instead of a rest mode that is not there.

        With "off" shown, the next press on the switch would mean "on" and end the retries (#6).
        """
        self._expected = None
        status = self.data.status if self.data else self.last_status
        self.async_set_updated_data(PS5Data(state=STATE_ON, status=status, transition=True))

    async def _standby_retry(self) -> None:
        while self._retry_delays:
            await asyncio.sleep(self._retry_delays.pop(0))
            if self.last_actual is not None and self.last_actual != STATE_ON:
                # Inzwischen im Ruhemodus oder ganz aus (z. B. am Controller oder am Netzschalter): fertig.
                # Nur last_status reichte nicht, denn bei „ganz aus“ antwortet die PS5 gar nicht mehr.
                break
            try:
                if await self._standby():
                    return  # if the console stays on nevertheless, the next poll after the transition continues
            except PS5AuthError:
                self.config_entry.async_start_reauth(self.hass)
                break
        else:
            _LOGGER.warning(
                "The PS5 did not go to rest mode after %s attempts (last: %s)",
                len(RETRY_DELAYS) + 1,
                self.last_rest_mode,
            )
        await self._end_transition()

    async def _end_transition(self) -> None:
        """Drop the expected state, from now on the console's real state counts again."""
        self._expected = None
        self._retry_delays = []
        self._retry_task = None  # done; the refresh must neither show it as running nor cancel it
        await self.async_request_refresh()

"""Optionaler PSN-Cloud-Teil: Präsenz (laufendes Spiel, Online-Status) jede Minute, Trophäen/Profil alle 15 Minuten.

The latest trophy (three more requests) is only fetched when the trophy counts changed since the last fetch.

Fällt die Cloud aus, bleiben nur diese Entitäten unbekannt – Steuerung und An/Aus laufen lokal weiter.
Das Erneuerungs-Token läuft fest ~10 Tage nach dem NPSSO-Tausch ab (die stündliche Erneuerung verlängert nicht, live
13.–25.10.2026). Darum bleibt das NPSSO gespeichert und liefert kurz vor Ablauf selbst ein neues. Erst wenn Sony das
NPSSO ablehnt (oder keins gespeichert ist), meldet eine Reparatur mit Einfügefeld das neue NPSSO an.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import logging
import time
from typing import TYPE_CHECKING, Any

import aiohttp
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_PSN_ACCOUNT_ID, CONF_PSN_EXPIRES, CONF_PSN_NPSSO, CONF_PSN_TOKEN, DOMAIN
from .psn import PSNClient, PSNError, PSNTokenError, async_account_id_for_token, async_token_from_npsso, clean_npsso

if TYPE_CHECKING:
    from .coordinator import PS5ConfigEntry

_LOGGER = logging.getLogger(__name__)

CLOUD_INTERVAL = timedelta(seconds=60)
# Trophäen und Profil ändern sich selten: jede 15. Runde
SLOW_EVERY = 15
# So früh vor Ablauf des Erneuerungs-Tokens erscheint die Reparatur (ohne gespeichertes NPSSO)
WARN_BEFORE = 7 * 24 * 3600
# So früh holt das gespeicherte NPSSO ein neues Erneuerungs-Token; klappt das nicht, erscheint die Reparatur
RENEW_BEFORE = 3 * 24 * 3600
SSO_URL = "https://ca.account.sony.com/api/v1/ssocookie"


def psn_session(hass: HomeAssistant, *, auto_cleanup: bool = True) -> aiohttp.ClientSession:
    """Own session without a cookie jar for everything that talks to Sony.

    Sony sets cookies when an NPSSO is exchanged. In HA's shared session they would stay, and aiohttp lets a stored
    cookie win over the `Cookie` header we send: a later exchange (new NPSSO from the repair, a second console with
    another account) would quietly use the old login. With auto_cleanup HA detaches the session when the entry is
    unloaded (created during setup) or HA stops; without it the caller has to call `detach()`.
    """
    return async_create_clientsession(hass, auto_cleanup=auto_cleanup, cookie_jar=aiohttp.DummyCookieJar())


async def async_exchange_npsso(hass: HomeAssistant, npsso: str) -> tuple[str, dict[str, Any]]:
    """NPSSO → (account ID, token answer), on a session of its own (setup, options, repair)."""
    session = psn_session(hass, auto_cleanup=False)
    try:
        token = await async_token_from_npsso(session, npsso)
        account_id = await async_account_id_for_token(session, str(token["access_token"]))
    finally:
        session.detach()
    return account_id, token


def issue_id(entry_id: str) -> str:
    return f"psn_token_{entry_id}"


@dataclass(slots=True)
class PSNData:
    presence: dict[str, Any] = field(default_factory=dict)
    trophies: dict[str, Any] = field(default_factory=dict)
    profile: dict[str, Any] = field(default_factory=dict)
    # Most recently earned trophy and the trophy counts it was fetched for (only fetched again when they change)
    latest_trophy: dict[str, Any] = field(default_factory=dict)
    latest_for: dict[str, Any] | None = None

    @property
    def game(self) -> dict[str, Any]:
        titles = self.presence.get("gameTitleInfoList") or []
        return dict(titles[0]) if titles else {}

    @property
    def platform(self) -> str | None:
        return (self.presence.get("primaryPlatformInfo") or {}).get("platform")

    @property
    def playing_on_ps5(self) -> bool:
        """A game on the PS5. Not tied to onlineStatus: with "appear offline" Sony still lists the running game but
        reports "offline" (#1), so whether the console is on comes from the local status (callers check it)."""
        info = self.presence.get("primaryPlatformInfo") or {}
        return bool(self.game) and str(info.get("platform", "")).upper() == "PS5"

    @property
    def cover_url(self) -> str | None:
        game = self.game
        return game.get("conceptIconUrl") or game.get("npTitleIconUrl") or None

    @property
    def avatar_url(self) -> str | None:
        avatars = self.profile.get("avatars") or []
        order = {"xl": 0, "l": 1, "m": 2, "s": 3}
        best = min(avatars, key=lambda a: order.get(str(a.get("size", "")).lower(), 9), default=None)
        return best.get("url") if best else None


class PSNCoordinator(DataUpdateCoordinator[PSNData]):
    def __init__(self, hass: HomeAssistant, entry: PS5ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=f"{DOMAIN}_psn", update_interval=CLOUD_INTERVAL)
        self._entry = entry
        # Created during setup, so HA detaches it again when the entry is unloaded
        self._session = psn_session(hass)
        self.client = PSNClient(
            self._session,
            str(entry.data[CONF_PSN_ACCOUNT_ID]),
            str(entry.data[CONF_PSN_TOKEN]),
            self._save_token,
            hass.config.language,
        )
        self.client.refresh_expires_at = entry.data.get(CONF_PSN_EXPIRES)
        self._round = 0
        # Sony hat das gespeicherte NPSSO abgelehnt: bis zum nächsten Laden nicht erneut versuchen
        self._npsso_rejected = False

    @callback
    def _save_token(self, token: dict[str, Any]) -> None:
        """Neuestes Erneuerungs-Token im Eintrag ablegen (ohne Neuladen)."""
        data = dict(self._entry.data)
        if (
            data.get(CONF_PSN_TOKEN) == token["refresh_token"]
            and data.get(CONF_PSN_EXPIRES) == token["refresh_expires_at"]
        ):
            return
        data[CONF_PSN_TOKEN] = token["refresh_token"]
        data[CONF_PSN_EXPIRES] = token["refresh_expires_at"]
        self.hass.config_entries.async_update_entry(self._entry, data=data)

    def _issue(self, *, expired: bool) -> None:
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id(self._entry.entry_id),
            is_fixable=True,
            severity=ir.IssueSeverity.ERROR if expired else ir.IssueSeverity.WARNING,
            translation_key="psn_token_expired" if expired else "psn_token_expiring",
            translation_placeholders={"name": self._entry.title, "sso_url": SSO_URL},
            data={"entry_id": self._entry.entry_id},
        )

    @property
    def _can_renew(self) -> bool:
        return bool(self._entry.data.get(CONF_PSN_NPSSO)) and not self._npsso_rejected

    async def _async_renew(self, *, force: bool = False) -> bool:
        """Mit dem gespeicherten NPSSO ein neues Erneuerungs-Token holen, wenn das alte bald (oder schon) abläuft."""
        if not self._can_renew:
            return False
        expires = self.client.refresh_expires_at
        if not force and (expires is None or expires - time.time() > RENEW_BEFORE):
            return False
        try:
            token = await async_token_from_npsso(self._session, str(self._entry.data[CONF_PSN_NPSSO]))
        except PSNTokenError:
            _LOGGER.warning("%s: Sony rejected the stored NPSSO token, a repair asks for a new one", self._entry.title)
            self._npsso_rejected = True
            return False
        except PSNError as err:
            _LOGGER.debug("PSN renewal via NPSSO failed, retrying next round: %s", err)
            return False
        self.client.store(token)
        return True

    async def _async_fetch(self, old: PSNData | None) -> PSNData:
        data = PSNData(presence=await self.client.presence())
        slow = self._round % SLOW_EVERY == 0
        if old is None or slow:
            data.trophies = await self.client.trophies()
            data.profile = await self.client.profile()
        else:
            data.trophies, data.profile = old.trophies, old.profile
        await self._async_latest_trophy(data, old, slow=old is None or slow)
        return data

    async def _async_latest_trophy(self, data: PSNData, old: PSNData | None, *, slow: bool) -> None:
        """Fetch the latest trophy (three requests) only in a trophy round and only when the counts changed since
        the last successful fetch, or nothing is known yet. A failed fetch is retried in the next trophy round."""
        counts = dict(data.trophies.get("earnedTrophies") or {})
        if old is not None and (not slow or old.latest_for == counts):
            data.latest_trophy, data.latest_for = old.latest_trophy, old.latest_for
            return
        try:
            data.latest_trophy = await self.client.latest_trophy()
        except PSNTokenError:
            raise
        except PSNError as err:
            # Keep the last known one; latest_for stays None, so the next trophy round tries again
            _LOGGER.debug("Latest trophy not available, retrying next round: %s", err)
            if old is not None:
                data.latest_trophy = old.latest_trophy
            return
        data.latest_for = counts

    async def _async_update_data(self) -> PSNData:
        await self._async_renew()
        try:
            try:
                data = await self._async_fetch(self.data)
            except PSNTokenError:
                # Schon abgelaufen (z. B. HA lange aus): einmal über das NPSSO retten
                if not await self._async_renew(force=True):
                    raise
                data = await self._async_fetch(self.data)
        except PSNTokenError as err:
            self._issue(expired=True)
            raise UpdateFailed(translation_domain=DOMAIN, translation_key="psn_expired") from err
        except PSNError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="psn_unreachable",
                translation_placeholders={"error": str(err)},
            ) from err
        expires = self.client.refresh_expires_at
        # Mit NPSSO lief die Erneuerung eben schon; ist der Ablauf trotzdem so nah, hat sie nicht geklappt
        warn_before = RENEW_BEFORE if self._can_renew else WARN_BEFORE
        if expires is not None and expires - time.time() < warn_before:
            self._issue(expired=False)
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id(self._entry.entry_id))
        self._round += 1
        return data


def cloud_data(account_id: str, token: dict[str, Any], npsso: str) -> dict[str, Any]:
    """Entry fields of the PSN cloud from a fresh NPSSO exchange (options, repair and initial setup)."""
    expires_in = token.get("refresh_token_expires_in")
    return {
        CONF_PSN_ACCOUNT_ID: account_id,
        CONF_PSN_TOKEN: token["refresh_token"],
        CONF_PSN_EXPIRES: time.time() + float(expires_in) if expires_in else None,
        CONF_PSN_NPSSO: clean_npsso(npsso),
    }


async def async_activate(hass: HomeAssistant, entry: PS5ConfigEntry, npsso: str) -> None:
    """NPSSO → Erneuerungs-Token + Konto-ID im Eintrag speichern und neu laden (Optionen und Reparatur).

    Das NPSSO bleibt mit im Eintrag, damit die Integration später selbst neue Erneuerungs-Tokens holen kann.
    """
    account_id, token = await async_exchange_npsso(hass, npsso)
    data = {**entry.data, **cloud_data(account_id, token, npsso)}
    hass.config_entries.async_update_entry(entry, data=data)
    ir.async_delete_issue(hass, DOMAIN, issue_id(entry.entry_id))
    hass.config_entries.async_schedule_reload(entry.entry_id)


def deactivate(hass: HomeAssistant, entry: PS5ConfigEntry) -> None:
    data = {
        k: v
        for k, v in entry.data.items()
        if k not in (CONF_PSN_ACCOUNT_ID, CONF_PSN_TOKEN, CONF_PSN_EXPIRES, CONF_PSN_NPSSO)
    }
    hass.config_entries.async_update_entry(entry, data=data)
    ir.async_delete_issue(hass, DOMAIN, issue_id(entry.entry_id))
    hass.config_entries.async_schedule_reload(entry.entry_id)

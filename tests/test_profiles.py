"""Additional PSN profiles (#3): subentry flow, values read with the owner's token, hidden data, play time."""

from __future__ import annotations

from datetime import datetime, timedelta
import re
from typing import Any
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.ps5 import psn
from custom_components.ps5.const import DOMAIN
from custom_components.ps5.diagnostics import async_get_config_entry_diagnostics
from custom_components.ps5.playtime import storage_key
from custom_components.ps5.psn import PSNTokenError

from .conftest import ENTRY_DATA, MAC, Console, status
from .test_cloud import ACCOUNT, CLOUD_DATA, EARNED, NP_ID, PRESENCE, PROFILE, TITLES, TROPHIES, mock_psn

FRIEND = "9876543210987654321"
OTHER = "1111222233334444555"
ONLINE_ID = "Kid_Player-7"
SUB_ID = "profile1"
SUBENTRY = {
    "data": {"account_id": FRIEND, "online_id": ONLINE_ID},
    "subentry_id": SUB_ID,
    "subentry_type": "profile",
    "title": ONLINE_ID,
    "unique_id": FRIEND,
}
FRIEND_PRESENCE = {
    "basicPresence": {
        "availability": "availableToPlay",
        "lastAvailableDate": "2026-11-29T17:00:00.000Z",
        "primaryPlatformInfo": {"onlineStatus": "online", "platform": "PS5"},
        "gameTitleInfoList": [
            {
                "npTitleId": "PPSA01234_00",
                "titleName": "Example Kart",
                "format": "PS5",
                "conceptIconUrl": "https://image.api.playstation.com/kart.png",
            }
        ],
    }
}
FRIEND_TROPHIES = {
    "trophyLevel": 21,
    "progress": 10,
    "earnedTrophies": {"platinum": 0, "gold": 2, "silver": 5, "bronze": 30},
}
FRIEND_PROFILE = {
    "onlineId": ONLINE_ID,
    "avatars": [{"size": "xl", "url": "https://image.api.playstation.com/kid.png"}],
}
LOOKUP = {"profile": {"accountId": FRIEND, "onlineId": "kid_player-7", "currentOnlineId": ONLINE_ID}}

E_ONLINE = "sensor.kid_player_7_online_status"
E_GAME = "sensor.kid_player_7_game"
E_LEVEL = "sensor.kid_player_7_trophy_level"
E_LATEST = "sensor.kid_player_7_latest_trophy"
E_TODAY = "sensor.kid_player_7_play_time_today"
E_WEEK = "sensor.kid_player_7_play_time_this_week"
E_ON = "binary_sensor.kid_player_7_on_this_ps5"
E_AVATAR = "image.kid_player_7_avatar"
E_COVER = "image.kid_player_7_game_cover"


def mock_profile(
    mock: AiohttpClientMocker,
    *,
    presence: dict[str, Any] = FRIEND_PRESENCE,
    presence_status: int = 200,
    trophies: dict[str, Any] = FRIEND_TROPHIES,
    trophies_status: int = 200,
    lookup: dict[str, Any] = LOOKUP,
    lookup_status: int = 200,
) -> None:
    """The friend's answers, registered after mock_psn (which clears the mock)."""
    mock.get(psn.PRESENCE_URL.format(account_id=FRIEND), status=presence_status, json=presence)
    mock.get(psn.TROPHY_URL.format(account_id=FRIEND), status=trophies_status, json=trophies)
    mock.get(psn.PROFILE_URL.format(account_id=FRIEND), json=FRIEND_PROFILE)
    mock.get(psn.TITLES_URL.format(account_id=FRIEND), json=TITLES)
    mock.get(psn.EARNED_URL.format(account_id=FRIEND, np_id=NP_ID), json=EARNED)
    lookup_url = re.compile(re.escape(psn.LOOKUP_URL.split("{")[0]))
    mock.get(lookup_url, status=lookup_status, json=lookup)


def mock_all(mock: AiohttpClientMocker, **kwargs: Any) -> None:
    mock_psn(mock)
    mock_profile(mock, **kwargs)


def _calls(mock: AiohttpClientMocker, url: str) -> int:
    return sum(1 for call in mock.mock_calls if str(call[1]).startswith(url))


async def _setup(hass: HomeAssistant, data: dict[str, Any] = CLOUD_DATA, *, profile: bool = True) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN, title="PS5-123", unique_id=MAC, data=data, subentries_data=[SUBENTRY] if profile else []
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def _start(hass: HomeAssistant, entry: MockConfigEntry, source: str = SOURCE_USER) -> Any:
    context: dict[str, Any] = {"source": source}
    if source == SOURCE_RECONFIGURE:
        context["subentry_id"] = SUB_ID
    return await hass.config_entries.subentries.async_init((entry.entry_id, "profile"), context=context)


# --- Subentry flow ---


async def test_add_profile(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker, frame_reports: list[str]
) -> None:
    """Online ID → account ID with the owner's token; the entry reloads and the profile gets its device."""
    mock_all(aioclient_mock)
    entry = await _setup(hass, profile=False)
    assert hass.states.get(E_ONLINE) is None
    result = await _start(hass, entry)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"online_id": " Kid_Player-7 "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == ONLINE_ID
    assert result["data"] == {"account_id": FRIEND, "online_id": ONLINE_ID}
    lookups = [c for c in aioclient_mock.mock_calls if str(c[1]).startswith(psn.LOOKUP_URL.format(online_id=ONLINE_ID))]
    assert lookups and "fields=accountId" in str(lookups[0][1])
    assert lookups[0][3]["Authorization"] == "Bearer acc"
    await hass.async_block_till_done(wait_background_tasks=True)
    (sub,) = entry.subentries.values()
    assert sub.unique_id == FRIEND
    assert hass.states.get(E_ONLINE).state == "availabletoplay"
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, f"{MAC}_psn_{FRIEND}"), entry.entry_id)
    assert device is not None and device.name == ONLINE_ID
    assert device.config_subentry_id == sub.subentry_id
    assert device.via_device_id == entry.runtime_data.device_id
    # No deprecation reports (HA 2026.12: device infos are dataclasses, no dict access)
    assert not [m for m in frame_reports if "'ps5'" in m]

    # The same profile a second time
    result = await _start(hass, entry)
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"online_id": ONLINE_ID})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"


async def test_add_profile_errors(hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker) -> None:
    mock_all(aioclient_mock, lookup_status=404)
    entry = await _setup(hass, profile=False)
    result = await _start(hass, entry)
    flow_id = result["flow_id"]
    result = await hass.config_entries.subentries.async_configure(flow_id, {"online_id": "a b"})
    assert result["errors"] == {"online_id": "invalid_online_id"}
    result = await hass.config_entries.subentries.async_configure(flow_id, {"online_id": ONLINE_ID})
    assert result["errors"] == {"online_id": "profile_not_found"}
    mock_all(aioclient_mock, lookup_status=500)
    result = await hass.config_entries.subentries.async_configure(flow_id, {"online_id": ONLINE_ID})
    assert result["errors"] == {"base": "psn_unreachable"}
    mock_all(aioclient_mock, lookup={"profile": {}})  # answer without an account ID
    result = await hass.config_entries.subentries.async_configure(flow_id, {"online_id": ONLINE_ID})
    assert result["errors"] == {"base": "psn_unreachable"}
    with patch.object(psn.PSNClient, "lookup", side_effect=PSNTokenError("expired")):
        result = await hass.config_entries.subentries.async_configure(flow_id, {"online_id": ONLINE_ID})
    assert result["errors"] == {"base": "psn_expired"}
    # The console's own account
    mock_all(aioclient_mock, lookup={"profile": {"accountId": ACCOUNT, "onlineId": "Testspieler_42"}})
    result = await hass.config_entries.subentries.async_configure(flow_id, {"online_id": "Testspieler_42"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "own_account"
    assert not entry.subentries


async def test_add_profile_needs_cloud(hass: HomeAssistant, console: Console) -> None:
    entry = await _setup(hass, ENTRY_DATA, profile=False)
    result = await _start(hass, entry)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "cloud_off"
    # Not loaded at all (e.g. disabled)
    assert await hass.config_entries.async_unload(entry.entry_id)
    result = await _start(hass, entry)
    assert result["reason"] == "cloud_off"


async def test_reconfigure_profile(hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker) -> None:
    """Renamed on PSN: same account, new title. Another account is refused."""
    mock_all(aioclient_mock, lookup={"profile": {"accountId": FRIEND, "onlineId": "Kid_Racer"}})
    entry = await _setup(hass)
    first = entry.runtime_data
    result = await _start(hass, entry, SOURCE_RECONFIGURE)
    assert result["step_id"] == "reconfigure"
    default = next(k.default() for k in result["data_schema"].schema if k == "online_id")
    assert default == ONLINE_ID
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"online_id": "Kid_Racer"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.subentries[SUB_ID].title == "Kid_Racer"
    assert entry.subentries[SUB_ID].data["online_id"] == "Kid_Racer"
    assert entry.runtime_data is not first  # reloaded
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, f"{MAC}_psn_{FRIEND}"), entry.entry_id)
    assert device is not None and device.name == "Kid_Racer"
    # Entities keep their IDs (unique ID by account)
    assert hass.states.get(E_ONLINE).state == "availabletoplay"

    mock_all(aioclient_mock, lookup={"profile": {"accountId": OTHER, "onlineId": "Someone_Else"}})
    result = await _start(hass, entry, SOURCE_RECONFIGURE)
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {"online_id": "Someone_Else"})
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "wrong_account"
    assert entry.subentries[SUB_ID].unique_id == FRIEND


# --- Values ---


async def test_profile_values(hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker) -> None:
    console.answer = status(True)
    mock_all(aioclient_mock)
    entry = await _setup(hass)
    state = hass.states.get
    assert state(E_ONLINE).state == "availabletoplay"
    assert state("sensor.kid_player_7_last_online").state.startswith("2026-11-29T17:00")
    game = state(E_GAME)
    assert game.state == "Example Kart"
    assert game.attributes["platform"] == "PS5"
    assert game.attributes["title_id"] == "PPSA01234_00"
    assert game.attributes["cover"] == "https://image.api.playstation.com/kart.png"
    assert state(E_LEVEL).state == "21"
    assert state("sensor.kid_player_7_gold_trophies").state == "2"
    assert state("sensor.kid_player_7_online_id").state == ONLINE_ID
    assert state(E_LATEST).state == "Welcome to the Coast"
    assert state(E_ON).state == "on"
    assert state(E_AVATAR).state not in ("unavailable", "unknown")
    assert state(E_COVER).state not in ("unavailable", "unknown")
    # The owner's values stay the owner's
    assert state("sensor.ps5_123_trophy_level").state == "312"
    assert state("sensor.ps5_123_game").state == "EA SPORTS FC 26"
    # No PS Plus or login sensor per profile
    assert state("binary_sensor.kid_player_7_playstation_plus") is None
    # Own device, connected via the console, entities tied to the subentry
    registry = dr.async_get(hass)
    console_device = registry.async_get_device_by_identifier((DOMAIN, MAC), entry.entry_id)
    device = registry.async_get_device_by_identifier((DOMAIN, f"{MAC}_psn_{FRIEND}"), entry.entry_id)
    assert device.via_device_id == console_device.id
    assert device.model == "PSN profile"
    entity = er.async_get(hass).async_get(E_LEVEL)
    assert entity.unique_id == f"{MAC}_psn_{FRIEND}_trophy_level"
    assert entity.config_subentry_id == SUB_ID
    # Console in rest mode: the profile is not on this PS5 any more, its game stays (it may play elsewhere)
    console.answer = status(False)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert state(E_ON).state == "off"
    assert state(E_GAME).state == "Example Kart"


async def test_profile_requests(hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker) -> None:
    """Per profile only its presence each minute; trophies in the slow round, latest trophy only on new counts."""
    mock_all(aioclient_mock)
    entry = await _setup(hass)
    coordinator = entry.runtime_data.psn
    trophy_url = psn.TROPHY_URL.format(account_id=FRIEND)
    titles_url = psn.TITLES_URL.format(account_id=FRIEND)
    assert _calls(aioclient_mock, titles_url) == 1
    mock_all(aioclient_mock)
    await coordinator.async_refresh()  # ordinary minute
    assert _calls(aioclient_mock, psn.PRESENCE_URL.format(account_id=FRIEND)) == 1
    assert _calls(aioclient_mock, trophy_url) == 0
    assert _calls(aioclient_mock, psn.PROFILE_URL.format(account_id=FRIEND)) == 0
    coordinator._round = 0
    await coordinator.async_refresh()  # slow round, same counts
    assert _calls(aioclient_mock, trophy_url) == 1
    assert _calls(aioclient_mock, titles_url) == 0
    more = {**FRIEND_TROPHIES, "earnedTrophies": {**FRIEND_TROPHIES["earnedTrophies"], "bronze": 31}}
    mock_all(aioclient_mock, trophies=more)
    coordinator._round = 0
    await coordinator.async_refresh()
    assert _calls(aioclient_mock, titles_url) == 1
    assert hass.states.get("sensor.kid_player_7_bronze_trophies").state == "31"


async def test_profile_not_visible(hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker) -> None:
    """Not friends or private: only the hidden part is unavailable, logged once, no repair, the owner unaffected."""
    mock_all(aioclient_mock, presence_status=403, trophies_status=403)
    with patch("custom_components.ps5.cloud._LOGGER") as log:
        entry = await _setup(hass)
        await _check_not_visible(hass, entry, aioclient_mock, log)


async def _check_not_visible(
    hass: HomeAssistant, entry: MockConfigEntry, aioclient_mock: AiohttpClientMocker, log: MagicMock
) -> None:
    state = hass.states.get
    for entity_id in (E_ONLINE, E_GAME, E_LEVEL, E_LATEST, E_ON, E_COVER, "sensor.kid_player_7_gold_trophies"):
        assert state(entity_id).state == "unavailable", entity_id
    assert state("sensor.kid_player_7_online_id").state == ONLINE_ID  # the profile itself is visible
    assert state(E_AVATAR).state not in ("unavailable", "unknown")
    assert state(E_TODAY).state == "0"
    assert state("sensor.ps5_123_trophy_level").state == "312"
    assert _calls(aioclient_mock, psn.TITLES_URL.format(account_id=FRIEND)) == 0  # no latest trophy when hidden
    assert log.warning.call_count == 1
    message = log.warning.call_args.args[0] % log.warning.call_args.args[1:]
    assert "presence, trophies" in message and ONLINE_ID in message and "PSN friends" in message
    assert not ir.async_get(hass).issues

    # Next minutes: still hidden, no new warning; trophies stay hidden until the next slow round
    coordinator = entry.runtime_data.psn
    await coordinator.async_refresh()
    assert log.warning.call_count == 1
    assert state(E_LEVEL).state == "unavailable"

    # Friends now: visible again
    mock_all(aioclient_mock)
    await coordinator.async_refresh()  # presence only
    assert state(E_ONLINE).state == "availabletoplay"
    assert state(E_LEVEL).state == "unavailable"
    coordinator._round = 0
    await coordinator.async_refresh()
    assert state(E_LEVEL).state == "21"
    assert state(E_LATEST).state == "Welcome to the Coast"
    infos = [c.args[0] % c.args[1:] for c in log.info.call_args_list]
    assert len(infos) == 2 and "presence" in infos[0] and "trophies" in infos[1]
    assert log.warning.call_count == 1


async def test_profile_failure_keeps_owner(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    """Sony failing for one profile: its entities are unavailable, the owner's stay; the next round recovers."""
    mock_psn(aioclient_mock)
    mock_profile(aioclient_mock, presence_status=500)
    entry = await _setup(hass)
    assert hass.states.get(E_LEVEL).state == "unavailable"
    assert hass.states.get("sensor.ps5_123_trophy_level").state == "312"
    coordinator = entry.runtime_data.psn
    assert coordinator.last_update_success
    mock_all(aioclient_mock)
    await coordinator.async_refresh()  # not a slow round, but after a failure the trophies come right away
    assert hass.states.get(E_LEVEL).state == "21"
    assert hass.states.get(E_LATEST).state == "Welcome to the Coast"
    # Failing again later: the latest trophy is kept for the next fetch (no extra requests once it works again)
    mock_psn(aioclient_mock)
    mock_profile(aioclient_mock, presence_status=500)
    await coordinator.async_refresh()
    assert hass.states.get(E_LATEST).state == "unavailable"
    assert coordinator.data.profiles[FRIEND].latest_trophy["name"] == "Welcome to the Coast"
    mock_all(aioclient_mock)
    await coordinator.async_refresh()
    assert hass.states.get(E_LATEST).state == "Welcome to the Coast"
    assert _calls(aioclient_mock, psn.TITLES_URL.format(account_id=FRIEND)) == 0


async def test_profile_token_error_is_the_owners(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    """A login error while reading a profile is the owner's login: the whole cloud fails and the repair follows."""
    mock_all(aioclient_mock)
    entry = await _setup(hass)
    original = psn.PSNClient.presence

    async def presence(self: psn.PSNClient, account_id: str | None = None) -> dict[str, Any]:
        if account_id == FRIEND:
            raise PSNTokenError("expired")
        return await original(self, account_id)

    with patch.object(psn.PSNClient, "presence", presence):
        await entry.runtime_data.psn.async_refresh()
    assert not entry.runtime_data.psn.last_update_success
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"psn_token_{entry.entry_id}") is not None


async def test_owner_forbidden_still_fails(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    """Sony refusing the owner's own data stays an error of the cloud, as before."""
    mock_psn(aioclient_mock, presence={})
    aioclient_mock.clear_requests()
    aioclient_mock.post(psn.TOKEN_URL, json={"access_token": "acc", "expires_in": 3600, "refresh_token": "r"})
    aioclient_mock.get(psn.PRESENCE_URL.format(account_id=ACCOUNT), status=403)
    await _setup(hass)
    assert hass.states.get("sensor.ps5_123_trophy_level").state == "unavailable"
    assert hass.states.get(E_LEVEL).state == "unavailable"


async def test_profiles_without_cloud(hass: HomeAssistant, console: Console) -> None:
    """Cloud switched off later: the profiles stay, but without entities."""
    await _setup(hass, ENTRY_DATA)
    assert hass.states.get(E_ONLINE) is None
    assert hass.states.get(E_TODAY) is None


# --- Play time, reload, removal ---

TZ = ZoneInfo("Europe/Berlin")


async def _advance(hass: HomeAssistant, freezer: FrozenDateTimeFactory, entry: MockConfigEntry, minutes: float) -> None:
    left = minutes
    while True:
        freezer.tick(timedelta(minutes=min(5, left)))
        left -= 5
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        if left <= 0:
            return


async def test_profile_play_time(
    hass: HomeAssistant,
    console: Console,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Counts while the console is on and the profile is on a PS5; per game while its presence lists one."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    freezer.move_to(datetime(2026, 11, 3, 16, 0, tzinfo=TZ))
    in_menu = {
        "basicPresence": {
            "availability": "availableToPlay",
            "primaryPlatformInfo": FRIEND_PRESENCE["basicPresence"]["primaryPlatformInfo"],
        }
    }
    mock_all(aioclient_mock, presence=in_menu)
    console.answer = status(True)
    entry = await _setup(hass)
    psn_coordinator = entry.runtime_data.psn
    await _advance(hass, freezer, entry, 10)  # on the PS5, in the menu
    today = hass.states.get(E_TODAY)
    assert today.state == "10"
    assert today.attributes["in_game"] == 0 and today.attributes["games"] == {}
    assert today.attributes["device_class"] == "duration"
    mock_all(aioclient_mock)  # starts a game
    await psn_coordinator.async_refresh()
    await _advance(hass, freezer, entry, 0)
    await _advance(hass, freezer, entry, 20)
    today = hass.states.get(E_TODAY)
    assert today.state == "30"
    assert today.attributes["in_game"] == 20 and today.attributes["games"] == {"Example Kart": 20}
    assert hass.states.get(E_WEEK).state == "30"
    assert hass.states.get(E_WEEK).attributes["last_reset"] == "2026-11-02T00:00:00+01:00"
    # The owner's console counter is separate
    assert hass.states.get("sensor.ps5_123_play_time_today").state == "30"
    offline = {"basicPresence": {"availability": "unavailable", "primaryPlatformInfo": {"onlineStatus": "offline"}}}
    mock_all(aioclient_mock, presence=offline)
    await psn_coordinator.async_refresh()
    await _advance(hass, freezer, entry, 0)
    await _advance(hass, freezer, entry, 15)
    assert hass.states.get(E_TODAY).state == "30"
    assert hass.states.get("sensor.ps5_123_play_time_today").state == "45"
    # Restart: own store per profile
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    stored = hass_storage[storage_key(entry.entry_id, SUB_ID)]["data"]
    assert stored["day"]["on"] == 30 * 60 and stored["day"]["games"] == {"Example Kart": 20 * 60}
    assert hass_storage[storage_key(entry.entry_id)]["data"]["day"]["on"] == 45 * 60
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(E_TODAY).state == "30"


async def test_cloud_failure_stops_profile_play_time(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(datetime(2026, 11, 3, 16, 0, tzinfo=TZ))
    mock_psn(aioclient_mock)
    mock_profile(aioclient_mock, presence_status=500)
    console.answer = status(True)
    entry = await _setup(hass)
    await _advance(hass, freezer, entry, 10)
    assert hass.states.get(E_TODAY).state == "0"


async def test_remove_profile(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker, hass_storage: dict[str, Any]
) -> None:
    """Removing the profile removes its device, entities and play time; the entry reloads without it."""
    mock_all(aioclient_mock)
    entry = await _setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)  # writes the profile's store
    assert storage_key(entry.entry_id, SUB_ID) in hass_storage
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.config_entries.async_remove_subentry(entry, SUB_ID)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert not entry.runtime_data.profile_playtime
    assert storage_key(entry.entry_id, SUB_ID) not in hass_storage
    assert storage_key(entry.entry_id) in hass_storage  # the console's counters stay
    assert dr.async_get(hass).async_get_device_by_identifier((DOMAIN, f"{MAC}_psn_{FRIEND}"), entry.entry_id) is None
    assert er.async_get(hass).async_get(E_LEVEL) is None
    assert hass.states.get("sensor.ps5_123_trophy_level").state == "312"


async def test_remove_profile_without_cloud(
    hass: HomeAssistant, console: Console, hass_storage: dict[str, Any]
) -> None:
    """A profile removed while the cloud is off still takes its stored play time along."""
    entry = MockConfigEntry(domain=DOMAIN, title="PS5-123", unique_id=MAC, data=ENTRY_DATA, subentries_data=[SUBENTRY])
    key = storage_key(entry.entry_id, SUB_ID)
    hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": {}}
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.config_entries.async_remove_subentry(entry, SUB_ID)
    await hass.async_block_till_done()
    assert key not in hass_storage


async def test_remove_entry_removes_profile_store(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker, hass_storage: dict[str, Any]
) -> None:
    mock_all(aioclient_mock)
    entry = await _setup(hass)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert storage_key(entry.entry_id, SUB_ID) not in hass_storage
    assert storage_key(entry.entry_id) not in hass_storage


async def test_token_save_does_not_reload(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    """The hourly token save updates the entry; only a changed profile list reloads it."""
    mock_all(aioclient_mock)
    entry = await _setup(hass)
    first = entry.runtime_data
    hass.config_entries.async_update_entry(entry, data={**entry.data, "psn_refresh_token": "refresh-3"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data is first


async def test_diagnostics_redact_profiles(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    mock_all(aioclient_mock, trophies_status=403)
    entry = await _setup(hass)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    (profile,) = diag["profiles"]
    assert profile["title"] == "**REDACTED**"
    assert profile["data"] == {"account_id": "**REDACTED**", "online_id": "**REDACTED**"}
    assert profile["fetched"] and not profile["failed"]
    assert profile["hidden"] == ["trophies"]
    assert profile["platform"] == "PS5" and profile["on_ps5"]
    assert FRIEND not in str(diag) and ONLINE_ID not in str(diag)


async def test_diagnostics_without_cloud(hass: HomeAssistant, console: Console) -> None:
    entry = await _setup(hass, ENTRY_DATA)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["profiles"] == [
        {
            "title": "**REDACTED**",
            "data": {"account_id": "**REDACTED**", "online_id": "**REDACTED**"},
            "fetched": False,
            "failed": None,
            "hidden": None,
            "platform": None,
            "on_ps5": None,
        }
    ]


def test_lookup_quotes_online_id() -> None:
    assert psn.ONLINE_ID.match("Kid_Player-7")
    assert not psn.ONLINE_ID.match("ab")
    assert not psn.ONLINE_ID.match("x/../y")


# Keep the shared fixtures referenced (PRESENCE etc. are the owner's answers in mock_psn)
assert PRESENCE and PROFILE and TROPHIES


async def test_profile_removed_while_not_loaded(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker, hass_storage: dict[str, Any]
) -> None:
    """Removed while the entry is disabled/unloaded: no reload runs, the next setup deletes the play time."""
    mock_all(aioclient_mock)
    entry = await _setup(hass)
    # Known in the console's store right away, before the profile's own store is ever written
    assert hass_storage[storage_key(entry.entry_id)]["data"]["profiles"] == [SUB_ID]
    assert await hass.config_entries.async_unload(entry.entry_id)
    key = storage_key(entry.entry_id, SUB_ID)
    assert key in hass_storage
    assert hass_storage[storage_key(entry.entry_id)]["data"]["profiles"] == [SUB_ID]
    assert hass.config_entries.async_remove_subentry(entry, SUB_ID)
    await hass.async_block_till_done()
    assert key in hass_storage  # not loaded: nothing ran yet
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert key not in hass_storage
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass_storage[storage_key(entry.entry_id)]["data"]["profiles"] == []


async def test_remove_entry_removes_known_profile_stores(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker, hass_storage: dict[str, Any]
) -> None:
    """A profile removed while unloaded, then the whole entry: its play time goes too."""
    mock_all(aioclient_mock)
    entry = await _setup(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass.config_entries.async_remove_subentry(entry, SUB_ID)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert storage_key(entry.entry_id, SUB_ID) not in hass_storage
    assert storage_key(entry.entry_id) not in hass_storage


async def test_profile_removed_during_setup(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker, hass_storage: dict[str, Any]
) -> None:
    """A removal while the setup still runs (before the update listener exists) still reloads without it."""
    mock_all(aioclient_mock)
    entry = MockConfigEntry(domain=DOMAIN, title="PS5-123", unique_id=MAC, data=CLOUD_DATA, subentries_data=[SUBENTRY])
    entry.add_to_hass(hass)
    original = hass.config_entries.async_forward_entry_setups

    async def forward(entry_: Any, platforms: Any) -> None:
        if SUB_ID in entry_.subentries:  # only in the first setup, not in the reload that follows
            hass.config_entries.async_remove_subentry(entry_, SUB_ID)
        await original(entry_, platforms)

    with patch.object(hass.config_entries, "async_forward_entry_setups", forward):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert not entry.runtime_data.profile_playtime
    assert storage_key(entry.entry_id, SUB_ID) not in hass_storage


async def test_no_count_after_unload(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """After its last save or removal a tracker ignores late polls, so no new save can bring the store back.

    (HA's Store.async_remove drops a save that is already pending; the test storage mock does not, so the test
    checks that no save is armed at all.)
    """
    mock_all(aioclient_mock)
    console.answer = status(True)
    entry = await _setup(hass)
    tracker = entry.runtime_data.profile_playtime[SUB_ID]
    await tracker.async_remove()
    before = tracker.day.on
    with patch.object(tracker._store, "async_delay_save") as delay_save:
        freezer.tick(timedelta(minutes=5))
        tracker.sample(dt_util.utcnow())
        await entry.runtime_data.async_refresh()  # a poll still runs until HA drops the entry's listeners
        await hass.async_block_till_done()
    delay_save.assert_not_called()
    assert tracker.day.on == before


async def test_remove_after_failed_setup(
    hass: HomeAssistant,
    console: Console,
    aioclient_mock: AiohttpClientMocker,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """The setup fails with a save of the play time still waiting: it must not come after the removal."""
    mock_all(aioclient_mock)
    entry = MockConfigEntry(domain=DOMAIN, title="PS5-123", data=CLOUD_DATA, subentries_data=[SUBENTRY])
    entry.add_to_hass(hass)
    with patch.object(hass.config_entries, "async_forward_entry_setups", side_effect=HomeAssistantError("failed")):
        await hass.config_entries.async_setup(entry.entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    freezer.tick(120)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not [key for key in hass_storage if key.startswith(f"{DOMAIN}.")]


async def test_remove_deletes_an_unreadable_file(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """Never loaded entry and files written by a newer version (after a downgrade)."""
    entry = MockConfigEntry(domain=DOMAIN, title="PS5-123", data=CLOUD_DATA, subentries_data=[SUBENTRY])
    entry.add_to_hass(hass)
    keys = [storage_key(entry.entry_id), *(storage_key(entry.entry_id, sid) for sid in entry.subentries)]
    for key in keys:
        hass_storage[key] = {"version": 99, "minor_version": 1, "key": key, "data": {}}
    await hass.config_entries.async_remove(entry.entry_id)
    assert not set(keys) & hass_storage.keys()


# --- Media player: the game of whoever is playing ---

E_PLAYER = "media_player.ps5_123"
IDLE_PRESENCE = {
    "basicPresence": {
        "availability": "unavailable",
        "primaryPlatformInfo": {"onlineStatus": "offline", "platform": "PS5"},
    }
}


async def _player(
    hass: HomeAssistant, mock: AiohttpClientMocker, owner: dict[str, Any], **friend: Any
) -> tuple[str, Any, Any, Any]:
    mock_psn(mock, presence=owner)
    mock_profile(mock, **friend)
    await _setup(hass)
    state = hass.states.get(E_PLAYER)
    assert state is not None
    attrs = state.attributes
    return state.state, attrs.get("media_title"), attrs.get("app_id"), attrs.get("entity_picture")


async def test_player_shows_profile_game(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    """The console's account is idle, a profile plays: its title, title ID and cover; the game sensor stays empty."""
    console.answer = status(on=True)
    assert await _player(hass, aioclient_mock, IDLE_PRESENCE) == (
        "playing",
        "Example Kart",
        "PPSA01234_00",
        "https://image.api.playstation.com/kart.png",
    )
    assert (state := hass.states.get("sensor.ps5_123_game")) is not None
    assert state.state == "unknown"
    assert (player := hass.states.get(E_PLAYER)) is not None
    assert player.attributes["app_name"] == ONLINE_ID


async def test_player_prefers_console_account(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    console.answer = status(on=True)
    _, title, _, _ = await _player(hass, aioclient_mock, PRESENCE)
    assert title == PRESENCE["basicPresence"]["gameTitleInfoList"][0]["titleName"]
    assert (player := hass.states.get(E_PLAYER)) is not None
    assert player.attributes["app_name"] == PROFILE["onlineId"]


async def test_player_without_online_id_keeps_title(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    """Without the PSN cloud nobody knows who plays: the title as before."""
    console.answer = status(on=True, app=("Local Game", "PPSA00001_00"))
    await _setup(hass, ENTRY_DATA, profile=False)
    assert (player := hass.states.get(E_PLAYER)) is not None
    assert (player.attributes["media_title"], player.attributes["app_name"]) == ("Local Game", "Local Game")


async def test_player_ignores_profile_not_on_this_console(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    """A game on a PS4 does not count."""
    console.answer = status(on=True)
    basic = FRIEND_PRESENCE["basicPresence"]
    ps4 = {"basicPresence": {**basic, "primaryPlatformInfo": {"onlineStatus": "online", "platform": "PS4"}}}
    state, title, _, cover = await _player(hass, aioclient_mock, IDLE_PRESENCE, presence=ps4)
    assert (state, title, cover) == ("on", None, None)


async def test_player_ignores_profile_while_console_rests(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    console.answer = status(on=False)
    state, title, _, cover = await _player(hass, aioclient_mock, IDLE_PRESENCE)
    assert (state, title, cover) == ("off", None, None)


async def test_player_ignores_failed_profile(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    console.answer = status(on=True)
    state, title, _, _ = await _player(hass, aioclient_mock, IDLE_PRESENCE, presence_status=500)
    assert (state, title) == ("on", None)

"""Einrichtung (Suche, PIN), DHCP-Erkennung, Neu koppeln, Neu konfigurieren."""

from __future__ import annotations

import json
from pathlib import Path
import time
from unittest.mock import patch

from homeassistant.config_entries import SOURCE_DHCP, SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
import voluptuous as vol

from custom_components.ps5 import psn
from custom_components.ps5.const import DOMAIN
from custom_components.ps5.protocol import PS5AuthError, PS5Error

from .conftest import ENTRY_DATA, HOST, MAC, Console

LINK = {"account_id": "1234567890123456789", "pin": "12345678"}


async def test_user_flow(hass: HomeAssistant, console: Console) -> None:
    # PSN-Integration vorhanden → Konto-ID vorausgefüllt
    MockConfigEntry(domain="playstation_network", unique_id="1234567890123456789").add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": HOST})
    assert result["step_id"] == "link"
    schema = result["data_schema"].schema
    default = next(k.default() for k in schema if k == "account_id")
    assert default == "1234567890123456789"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**LINK, "pin": "123"})
    assert result["errors"] == {"pin": "invalid_pin"}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {**LINK, "account_id": "abc"})
    assert result["errors"] == {"account_id": "invalid_account"}
    console.register_error = PS5Error("nicht im Kopplungsmodus")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], LINK)
    assert result["errors"] == {"base": "not_linking"}
    console.register_error = PS5AuthError("falsche PIN")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], LINK)
    assert result["errors"] == {"base": "link_failed"}
    console.register_error = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], LINK)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "PS5-123"
    assert result["result"].unique_id == MAC
    assert result["data"]["regist_key"] == "6162636431323334"


async def test_user_flow_no_answer(hass: HomeAssistant, console: Console) -> None:
    console.answer = None
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": "192.0.2.99"})
    assert result["errors"] == {"base": "cannot_connect"}


async def test_dhcp(hass: HomeAssistant, console: Console) -> None:
    info = DhcpServiceInfo(ip=HOST, hostname="ps5-123", macaddress="aabbccddeeff")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_DHCP}, data=info)
    assert result["step_id"] == "link"
    hass.config_entries.flow.async_abort(result["flow_id"])

    # schon eingerichtet → nur die Adresse nachziehen
    entry = MockConfigEntry(domain=DOMAIN, unique_id=MAC, data={**ENTRY_DATA, "host": "192.0.2.1"})
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_DHCP}, data=info)
    assert result["reason"] == "already_configured"
    assert entry.data["host"] == HOST


async def test_dhcp_new_address_reloads(
    hass: HomeAssistant, setup: MockConfigEntry, console: Console, frame_reports: list[str]
) -> None:
    """A new address from DHCP reloads the loaded entry through its update listener (HA 2026.12 reports a flow
    that reloads an entry with an update listener itself)."""
    first = setup.runtime_data
    info = DhcpServiceInfo(ip="192.0.2.88", hostname="ps5-123", macaddress="aabbccddeeff")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_DHCP}, data=info)
    assert result["reason"] == "already_configured"
    await hass.async_block_till_done()
    assert setup.data["host"] == "192.0.2.88"
    assert setup.runtime_data is not first and setup.runtime_data.host == "192.0.2.88"
    assert not [m for m in frame_reports if "update listener" in m]


async def test_dhcp_no_answer(hass: HomeAssistant, console: Console) -> None:
    console.answer = None
    info = DhcpServiceInfo(ip=HOST, hostname="ps5-123", macaddress="aabbccddeeff")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_DHCP}, data=info)
    assert result["reason"] == "cannot_connect"


async def test_reauth(hass: HomeAssistant, setup: MockConfigEntry, console: Console) -> None:
    # Cloud eingerichtet: Neu koppeln darf die PSN-Felder nicht wegwerfen
    hass.config_entries.async_update_entry(
        setup, data={**setup.data, "psn_account_id": "1234567890123456789", "psn_refresh_token": "refresh-1"}
    )
    first = setup.runtime_data
    result = await setup.start_reauth_flow(hass)
    assert result["step_id"] == "link"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], LINK)
    assert result["reason"] == "reauth_successful"
    assert console.calls[-1] == "register:12345678"
    assert setup.data["regist_key"] == "6162636431323334"
    assert setup.data["psn_refresh_token"] == "refresh-1"
    assert setup.data["psn_account_id"] == "1234567890123456789"
    await hass.async_block_till_done()
    assert setup.runtime_data is not first  # reloaded with the new keys (by hand, the update listener skips it)


async def test_reconfigure(
    hass: HomeAssistant, setup: MockConfigEntry, console: Console, frame_reports: list[str]
) -> None:
    first = setup.runtime_data
    result = await setup.start_reconfigure_flow(hass)
    console.answer = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": "192.0.2.77"})
    assert result["errors"] == {"base": "cannot_connect"}
    from .conftest import status

    console.answer = status(False)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": "192.0.2.77"})
    assert result["reason"] == "reconfigure_successful"
    assert setup.data["host"] == "192.0.2.77"
    await hass.async_block_till_done()
    assert setup.runtime_data is not first and setup.runtime_data.host == "192.0.2.77"
    assert not [m for m in frame_reports if "update listener" in m]


def test_translations_complete() -> None:
    root = Path(__file__).parent.parent / "custom_components" / "ps5"

    def keys(tree: object, prefix: str = "") -> set[str]:
        if not isinstance(tree, dict):
            return {prefix}
        return {k for key, value in tree.items() for k in keys(value, f"{prefix}.{key}")}

    strings = keys(json.loads((root / "strings.json").read_text()))
    languages = sorted(path.stem for path in (root / "translations").glob("*.json"))
    assert languages == ["de", "en", "es", "fr", "it", "nl"]
    for language in languages:
        assert keys(json.loads((root / "translations" / f"{language}.json").read_text())) == strings


def test_address_hint_in_every_language() -> None:
    """Setup and reconfigure explain a fixed IP (DHCP reservation) or a host name in every language."""
    root = Path(__file__).parent.parent / "custom_components" / "ps5"
    for path in [root / "strings.json", *sorted((root / "translations").glob("*.json"))]:
        steps = json.loads(path.read_text(encoding="utf-8"))["config"]["step"]
        for step in ("user", "reconfigure"):
            assert "DHCP" in steps[step]["description"], (path.name, step)
            assert steps[step]["data_description"]["host"], (path.name, step)


async def _to_link(hass: HomeAssistant) -> str:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": HOST})
    assert result["step_id"] == "link"
    return str(result["flow_id"])


def _mock_sony(aioclient_mock: AiohttpClientMocker, *, code: bool = True, account_status: int = 200) -> None:
    location = (
        "com.scee.psxandroid.scecompcall://redirect?code=v3.ABC"
        if code
        else "x://redirect?error=login_required&error_code=4165"
    )
    aioclient_mock.get(psn.AUTHORIZE_URL, status=302, headers={"Location": location})
    aioclient_mock.post(
        psn.TOKEN_URL, json={"access_token": "tok", "refresh_token": "refresh-1", "refresh_token_expires_in": 864000}
    )
    aioclient_mock.get(psn.ACCOUNT_URL, status=account_status, json={"accountId": "1234567890123456789"})


async def test_link_with_npsso(hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker) -> None:
    _mock_sony(aioclient_mock)
    flow_id = await _to_link(hass)
    # das ganze kopierte JSON geht auch
    result = await hass.config_entries.flow.async_configure(
        flow_id, {"account_id": "", "npsso": '{"npsso":"' + "a" * 64 + '"}', "psn_cloud": False, "pin": "12345678"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["account_id"] == "1234567890123456789"
    # box unticked: only the account ID, the token is not stored
    assert not any(key.startswith("psn_") or key == "npsso" for key in result["data"])
    _method, _url, _data, headers = aioclient_mock.mock_calls[0]
    assert headers["Cookie"] == "npsso=" + "a" * 64


async def test_link_npsso_errors(hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker) -> None:
    flow_id = await _to_link(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, {"account_id": "", "pin": "12345678"})
    assert result["errors"] == {"base": "account_missing"}

    _mock_sony(aioclient_mock, code=False)
    result = await hass.config_entries.flow.async_configure(flow_id, {"npsso": "alt", "pin": "12345678"})
    assert result["errors"] == {"npsso": "invalid_npsso"}

    aioclient_mock.clear_requests()
    _mock_sony(aioclient_mock, account_status=500)
    result = await hass.config_entries.flow.async_configure(flow_id, {"npsso": "x", "pin": "12345678"})
    assert result["errors"] == {"base": "psn_unreachable"}

    # Kopplung scheitert an der PIN → die nachgeschlagene ID bleibt im Formular
    aioclient_mock.clear_requests()
    _mock_sony(aioclient_mock)
    console.register_error = PS5AuthError("falsche PIN")
    result = await hass.config_entries.flow.async_configure(flow_id, {"npsso": "x", "pin": "12345678"})
    assert result["errors"] == {"base": "link_failed"}
    default = next(k.default() for k in result["data_schema"].schema if k == "account_id")
    assert default == "1234567890123456789"


async def test_link_npsso_enables_cloud(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    """The NPSSO from setup also switches on the PSN cloud (box ticked by default), kept across a PIN retry."""
    _mock_sony(aioclient_mock)
    flow_id = await _to_link(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, {"pin": "1"})
    default = next(k.default() for k in result["data_schema"].schema if k == "psn_cloud")
    assert default is True
    console.register_error = PS5AuthError("wrong PIN")
    result = await hass.config_entries.flow.async_configure(flow_id, {"npsso": "b" * 64, "pin": "12345678"})
    assert result["errors"] == {"base": "link_failed"}
    console.register_error = None
    aioclient_mock.clear_requests()  # the PIN retry does not ask Sony again
    with patch("custom_components.ps5.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"account_id": "1234567890123456789", "pin": "12345678"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    data = result["data"]
    assert data["account_id"] == data["psn_account_id"] == "1234567890123456789"
    assert data["psn_refresh_token"] == "refresh-1"
    assert data["psn_npsso"] == "b" * 64
    assert data["psn_refresh_expires"] > time.time() + 863000
    assert "psn_cloud" not in data and "npsso" not in data
    assert aioclient_mock.call_count == 0


async def test_link_npsso_with_account_id_enables_cloud(
    hass: HomeAssistant, console: Console, aioclient_mock: AiohttpClientMocker
) -> None:
    """Account ID typed in and NPSSO pasted: the NPSSO still goes to the cloud."""
    _mock_sony(aioclient_mock)
    flow_id = await _to_link(hass)
    with patch("custom_components.ps5.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(flow_id, {**LINK, "npsso": "c" * 64})
    assert result["data"]["psn_npsso"] == "c" * 64


async def test_reauth_keeps_cloud_untouched(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, setup: MockConfigEntry, console: Console
) -> None:
    """Re-pairing never changes the cloud: no box, an NPSSO there only looks up the account ID."""
    _mock_sony(aioclient_mock)
    result = await setup.start_reauth_flow(hass)
    assert not any(k == "psn_cloud" for k in result["data_schema"].schema)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"account_id": "", "npsso": "d" * 64, "pin": "12345678"}
    )
    assert result["reason"] == "reauth_successful"
    assert not any(key.startswith("psn_") for key in setup.data)
    await hass.async_block_till_done()


async def test_host_with_spaces_is_trimmed(hass: HomeAssistant, setup: MockConfigEntry, console: Console) -> None:
    """An address pasted with a space or line break around it is used without them: the lookup fails otherwise
    and the console looks like it does not answer."""
    result = await setup.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": " 192.0.2.77\n"})
    assert result["reason"] == "reconfigure_successful"
    assert setup.data["host"] == "192.0.2.77"
    await hass.async_block_till_done()

    await hass.config_entries.async_remove(setup.entry_id)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": f" {HOST} "})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], LINK)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["host"] == HOST


async def test_user_flow_hides_consoles_already_set_up(
    hass: HomeAssistant, setup: MockConfigEntry, console: Console
) -> None:
    """A second PS5 is added from the list: the console that is already set up is not offered (picking it ended
    the flow with "already set up")."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["step_id"] == "user"
    field = next(k for k in result["data_schema"].schema if k == "host")
    assert field.default is vol.UNDEFINED
    assert result["data_schema"].schema[field] is str


def suggested(result) -> dict:
    """What the form shows after an error (suggested values win over defaults in the frontend)."""
    return {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description and "suggested_value" in key.description
    }


async def test_errors_keep_what_was_typed(hass: HomeAssistant, console: Console) -> None:
    """A wrong PIN must not cost the 19-digit ID and the 64-character token; only the PIN is typed again."""
    good = console.answer
    console.answer = None
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": "192.0.2.99"})
    assert suggested(result) == {"host": "192.0.2.99"}
    console.answer = good
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": HOST})
    assert suggested(result) == {}

    console.register_error = PS5AuthError("wrong PIN")
    typed = {**LINK, "npsso": "x" * 64, "psn_cloud": False}
    result = await hass.config_entries.flow.async_configure(result["flow_id"], typed)
    assert result["errors"] == {"base": "link_failed"}
    assert suggested(result) == {"account_id": LINK["account_id"], "npsso": "x" * 64, "psn_cloud": False}


async def test_reconfigure_keeps_the_address(hass: HomeAssistant, setup: MockConfigEntry, console: Console) -> None:
    result = await setup.start_reconfigure_flow(hass)
    console.answer = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": "192.0.2.77"})
    assert suggested(result) == {"host": "192.0.2.77"}


async def test_setup_again_after_an_abandoned_dialog(hass: HomeAssistant, console: Console) -> None:
    """The browser or app closed at the PIN step (for example to fetch the NPSSO token) leaves its flow open, and a
    discovered console has one as well. Neither may block adding the console by hand."""
    info = DhcpServiceInfo(ip=HOST, hostname="ps5-123", macaddress="aabbccddeeff")
    await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_DHCP}, data=info)
    for _ in range(2):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": HOST})
        assert result["type"] is FlowResultType.FORM and result["step_id"] == "link"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], LINK)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert not hass.config_entries.flow.async_progress()  # the others end with it

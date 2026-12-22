"""Einrichtung: PS5 finden (Broadcast oder DHCP), PSN-Konto-ID, PIN aus „Gerät verknüpfen“."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.device_registry import format_mac
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
import voluptuous as vol

from .cloud import SSO_URL, async_activate, async_exchange_npsso, cloud_data, deactivate
from .const import (
    CONF_ACCOUNT_ID,
    CONF_DISABLE_CLOUD,
    CONF_NPSSO,
    CONF_ONLINE_ID,
    CONF_PIN,
    CONF_PSN_ACCOUNT_ID,
    CONF_PSN_CLOUD,
    CONF_PSN_TOKEN,
    CONF_REGIST_KEY,
    CONF_RP_KEY,
    CONF_WAKE_ENTITY,
    DOMAIN,
    SUBENTRY_PROFILE,
)
from .protocol import (
    PS5AuthError,
    PS5Error,
    PS5Status,
    account_id_b64,
    async_discover,
    async_get_status,
    async_register,
)
from .psn import ONLINE_ID, PSNError, PSNNotVisibleError, PSNTokenError

_PIN = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.NUMBER))
_SECRET = selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD))
# Wake entity (#4): something that can be pressed or started
_WAKE_ENTITY = selector.EntitySelector(selector.EntitySelectorConfig(domain=["button", "input_button", "script"]))


def _valid_pin(pin: str) -> bool:
    return pin.isdigit() and len(pin) == 8


class PS5OptionsFlow(OptionsFlow):
    """PSN-Cloud (Spiel, Trophäen …) einschalten, Token erneuern oder ausschalten; wake entity for "fully off"."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self.config_entry
        active = bool(entry.data.get(CONF_PSN_TOKEN))
        errors: dict[str, str] = {}
        wake_entity = entry.options.get(CONF_WAKE_ENTITY)
        if user_input is not None:
            # The wake entity (#4) is the only stored option: an emptied field removes it
            wake_entity = user_input.get(CONF_WAKE_ENTITY)
            options = {CONF_WAKE_ENTITY: wake_entity} if wake_entity else {}
            npsso = str(user_input.get(CONF_NPSSO) or "").strip()
            if user_input.get(CONF_DISABLE_CLOUD):
                deactivate(self.hass, entry)
                return self.async_create_entry(data=options)
            if not npsso:
                return self.async_create_entry(data=options)  # PSN-Cloud unverändert
            try:
                await async_activate(self.hass, entry, npsso)
            except PSNTokenError:
                errors[CONF_NPSSO] = "invalid_npsso"
            except PSNError:
                errors["base"] = "psn_unreachable"
            else:
                return self.async_create_entry(data=options)
        fields: dict[vol.Marker, Any] = {vol.Optional(CONF_NPSSO): _SECRET}
        if active:
            fields[vol.Optional(CONF_DISABLE_CLOUD, default=False)] = bool
        fields[vol.Optional(CONF_WAKE_ENTITY, description={"suggested_value": wake_entity})] = _WAKE_ENTITY
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(fields),
            description_placeholders={"sso_url": SSO_URL},
            errors=errors,
        )


class PSNProfileFlow(ConfigSubentryFlow):
    """Additional PSN profile (#3): found by its online ID with the console owner's PSN login."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return await self._async_step_profile("user", user_input, None)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """New online ID of the same account (renamed on PSN); another account is a new profile."""
        return await self._async_step_profile("reconfigure", user_input, self._get_reconfigure_subentry())

    async def _async_step_profile(
        self, step_id: str, user_input: dict[str, Any] | None, subentry: ConfigSubentry | None
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        psn = entry.runtime_data.psn if entry.state is ConfigEntryState.LOADED else None
        if psn is None or not entry.data.get(CONF_PSN_TOKEN):
            return self.async_abort(reason="cloud_off")
        errors: dict[str, str] = {}
        if user_input is not None:
            online_id = str(user_input[CONF_ONLINE_ID]).strip()
            if not ONLINE_ID.match(online_id):
                errors[CONF_ONLINE_ID] = "invalid_online_id"
            else:
                try:
                    account_id, online_id = await psn.client.lookup(online_id)
                except PSNTokenError:
                    errors["base"] = "psn_expired"
                except PSNNotVisibleError:
                    errors[CONF_ONLINE_ID] = "profile_not_found"
                except PSNError:
                    errors["base"] = "psn_unreachable"
                else:
                    data = {CONF_ACCOUNT_ID: account_id, CONF_ONLINE_ID: online_id}
                    if account_id == str(entry.data.get(CONF_PSN_ACCOUNT_ID)):
                        return self.async_abort(reason="own_account")
                    if subentry is not None:
                        if account_id != subentry.unique_id:
                            return self.async_abort(reason="wrong_account")
                        return self.async_update_and_abort(entry, subentry, title=online_id, data=data)
                    if any(sub.unique_id == account_id for sub in entry.subentries.values()):
                        return self.async_abort(reason="already_configured")
                    return self.async_create_entry(title=online_id, data=data, unique_id=account_id)
        default = subentry.data.get(CONF_ONLINE_ID, subentry.title) if subentry else vol.UNDEFINED
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_ONLINE_ID, default=default): str}), user_input
            ),
            description_placeholders={"name": entry.title},
            errors=errors,
        )


class PS5ConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> PS5OptionsFlow:
        return PS5OptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_PROFILE: PSNProfileFlow}

    def __init__(self) -> None:
        self._host = ""
        self._status: PS5Status | None = None
        self._found: dict[str, PS5Status] = {}
        self._account = ""
        # PSN cloud fields from the NPSSO entered during setup; kept while the PIN is retried
        self._cloud: dict[str, Any] = {}

    def _psn_account_id(self) -> str:
        """Konto-ID aus der PlayStation-Network-Integration vorschlagen (deren unique_id), falls vorhanden."""
        for entry in self.hass.config_entries.async_entries("playstation_network"):
            if entry.unique_id and entry.unique_id.isdigit():
                return entry.unique_id
        return ""

    async def _use_host(self, host: str) -> str | None:
        status = await async_get_status(host)
        if status is None:
            return "cannot_connect"
        # By hand it also works while another dialog for this console is open: discovered, or the browser was closed at
        # the PIN step to fetch the NPSSO token. Home Assistant ends the others once the console is added.
        await self.async_set_unique_id(format_mac(status.mac), raise_on_progress=self.source != SOURCE_USER)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host}, reload_on_update=False)
        self._host, self._status = host, status
        self.context["title_placeholders"] = {"name": status.host_name}
        return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            # An address pasted with a space or line break around it does not resolve
            if (error := await self._use_host(str(user_input[CONF_HOST]).strip())) is None:
                return await self.async_step_link()
            errors["base"] = error
        else:
            # Consoles that are already set up are not offered again: picking one ended the flow
            configured = self._async_current_ids(include_ignore=False)
            found = await async_discover()
            self._found = {ip: status for ip, status in found.items() if format_mac(status.mac) not in configured}
        hosts = list(self._found)
        default = hosts[0] if hosts else vol.UNDEFINED
        field: Any = (
            selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        selector.SelectOptionDict(value=ip, label=f"{status.host_name} ({ip})")
                        for ip, status in self._found.items()
                    ],
                    custom_value=True,
                )
            )
            if hosts
            else str
        )
        schema = vol.Schema({vol.Required(CONF_HOST, default=default): field})
        # After an error the address stays, so a typo can be corrected
        return self.async_show_form(
            step_id="user", data_schema=self.add_suggested_values_to_schema(schema, user_input), errors=errors
        )

    async def async_step_dhcp(self, discovery_info: DhcpServiceInfo) -> ConfigFlowResult:
        await self.async_set_unique_id(format_mac(discovery_info.macaddress))
        self._abort_if_unique_id_configured(updates={CONF_HOST: discovery_info.ip}, reload_on_update=False)
        if await self._use_host(discovery_info.ip) is not None:
            return self.async_abort(reason="cannot_connect")
        return await self.async_step_link()

    async def async_step_link(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Konto-ID (oder NPSSO zum Nachschlagen) + PIN; die PS5 muss gerade „Gerät verknüpfen“ zeigen."""
        errors: dict[str, str] = {}
        if user_input is not None:
            account = str(user_input.get(CONF_ACCOUNT_ID) or "").strip()
            npsso = str(user_input.get(CONF_NPSSO) or "").strip()
            pin = str(user_input[CONF_PIN]).strip()
            # Only a new setup takes over the cloud; reauth keeps the entry's cloud fields as they are
            use_cloud = self.source != "reauth" and bool(user_input.get(CONF_PSN_CLOUD, True))
            if npsso and (not account or use_cloud):
                try:
                    psn_account, token = await async_exchange_npsso(self.hass, npsso)
                except PSNTokenError:
                    errors[CONF_NPSSO] = "invalid_npsso"
                except PSNError:
                    errors["base"] = "psn_unreachable"
                else:
                    if "refresh_token" in token:
                        self._cloud = cloud_data(psn_account, token, npsso)
                    if not account:
                        account = psn_account
                        self._account = account  # bleibt im Formular stehen, falls die PIN noch nicht passt
            elif not account:
                errors["base"] = "account_missing"
            if account and not errors:
                try:
                    account_id_b64(account)
                except ValueError:
                    errors[CONF_ACCOUNT_ID] = "invalid_account"
            if not _valid_pin(pin):
                errors[CONF_PIN] = "invalid_pin"
            if not errors:
                try:
                    reg = await async_register(self._host, account, pin)
                except PS5AuthError:
                    errors["base"] = "link_failed"
                except PS5Error:
                    errors["base"] = "not_linking"
                else:
                    data = {
                        CONF_HOST: self._host,
                        CONF_ACCOUNT_ID: account,
                        CONF_REGIST_KEY: reg.regist_key,
                        CONF_RP_KEY: reg.rp_key,
                    }
                    if self.source == "reauth":
                        # data_updates statt data: die PSN-Cloud-Felder im Eintrag bleiben erhalten.
                        # Reload by hand: the entry's update listener only follows the profiles (#3)
                        entry = self._get_reauth_entry()
                        result = self.async_update_and_abort(entry, data_updates=data)
                        self.hass.config_entries.async_schedule_reload(entry.entry_id)
                        return result
                    if use_cloud:
                        data.update(self._cloud)
                    title = self._status.host_name if self._status else reg.nickname
                    return self.async_create_entry(title=title, data=data)
        account_default = self._account or self._psn_account_id()
        fields: dict[vol.Marker, Any] = {
            vol.Optional(CONF_ACCOUNT_ID, default=account_default): str,
            vol.Optional(CONF_NPSSO): _SECRET,
        }
        if self.source != "reauth":
            fields[vol.Optional(CONF_PSN_CLOUD, default=True)] = bool
        fields[vol.Required(CONF_PIN)] = _PIN
        # After an error only the PIN is asked again: the console shows a new one, the ID and the long token stay.
        # Empty fields are left out, so an ID looked up with the token is filled in.
        typed = {key: value for key, value in (user_input or {}).items() if key != CONF_PIN and value not in (None, "")}
        return self.async_show_form(
            step_id="link",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(fields), typed),
            description_placeholders={
                "name": self._status.host_name if self._status else "PS5",
                "sso_url": SSO_URL,
            },
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Kopplung wurde in der PS5 gelöscht: neu koppeln."""
        self._host = entry_data[CONF_HOST]
        self._account = str(entry_data.get(CONF_ACCOUNT_ID, ""))
        self._status = await async_get_status(self._host)
        return await self.async_step_link()

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Neue IP-Adresse (die Kopplung bleibt)."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = str(user_input[CONF_HOST]).strip()
            status = await async_get_status(host)
            if status is None:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(format_mac(status.mac))
                self._abort_if_unique_id_mismatch(reason="wrong_device")
                # The entry's update listener reloads for the new address
                return self.async_update_and_abort(entry, data={**entry.data, CONF_HOST: host})
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema({vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str}), user_input
            ),
            errors=errors,
        )

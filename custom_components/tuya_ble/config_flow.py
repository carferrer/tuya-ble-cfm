"""Config flow for Tuya BLE integration."""

from __future__ import annotations

from functools import partial
import logging
import pycountry
from typing import Any

import voluptuous as vol
from tuya_iot import AuthType

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    OptionsFlowWithConfigEntry,
)
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_clear_address_from_match_history,
    async_clear_advertisement_history,
    async_discovered_service_info,
)
from homeassistant.const import (
    CONF_ADDRESS,
    CONF_COUNTRY_CODE,
    CONF_PASSWORD,
    CONF_USERNAME,
)
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowHandler, FlowResult
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .tuya_ble import SERVICE_UUID, TuyaBLEDeviceCredentials

from .connection_policy import (
    CONF_CONNECTION_MODE,
    CONF_SYNC_INTERVAL,
    CONNECTION_MODES,
    DEFAULT_CONNECTION_MODE,
    DEFAULT_SYNC_INTERVAL,
    SYNC_INTERVALS,
)
from .const import (
    TUYA_COUNTRIES,
    TUYA_SMART_APP,
    SMARTLIFE_APP,
    TUYA_RESPONSE_SUCCESS,
    TUYA_RESPONSE_CODE,
    TUYA_RESPONSE_MSG,
    CONF_ACCESS_ID,
    CONF_ACCESS_SECRET,
    CONF_APP_TYPE,
    CONF_AUTH_TYPE,
    CONF_ENDPOINT,
    DOMAIN,
)
from .devices import TuyaBLEData, get_device_readable_name
from .discovery import valid_advertisement
from .cloud import HASSTuyaBLEDeviceManager
from .dlock_unlock import CONF_DLOCK_SEED, PRODUCT_ID as DLOCK_PRODUCT_ID, seed_record

_LOGGER = logging.getLogger(__name__)


async def _try_login(
    manager: HASSTuyaBLEDeviceManager,
    user_input: dict[str, Any],
    errors: dict[str, str],
    placeholders: dict[str, Any],
) -> dict[str, Any] | None:
    response: dict[Any, Any] | None
    data: dict[str, Any]

    country = [
        country
        for country in TUYA_COUNTRIES
        if country.name == user_input[CONF_COUNTRY_CODE]
    ][0]

    data = {
        CONF_ENDPOINT: country.endpoint,
        CONF_AUTH_TYPE: AuthType.CUSTOM,
        CONF_ACCESS_ID: user_input[CONF_ACCESS_ID],
        CONF_ACCESS_SECRET: user_input[CONF_ACCESS_SECRET],
        CONF_USERNAME: user_input[CONF_USERNAME],
        CONF_PASSWORD: user_input[CONF_PASSWORD],
        CONF_COUNTRY_CODE: country.country_code,
    }

    for app_type in (TUYA_SMART_APP, SMARTLIFE_APP, ""):
        data[CONF_APP_TYPE] = app_type
        if app_type == "":
            data[CONF_AUTH_TYPE] = AuthType.CUSTOM
        else:
            data[CONF_AUTH_TYPE] = AuthType.SMART_HOME

        response = await manager._login(data, True)

        if response.get(TUYA_RESPONSE_SUCCESS, False):
            return data

    errors["base"] = "login_error"
    if response:
        placeholders.update(
            {
                TUYA_RESPONSE_CODE: response.get(TUYA_RESPONSE_CODE),
                TUYA_RESPONSE_MSG: response.get(TUYA_RESPONSE_MSG),
            }
        )

    return None


async def _show_login_form(
    flow: FlowHandler,
    user_input: dict[str, Any],
    errors: dict[str, str],
    placeholders: dict[str, Any],
    *,
    include_connection_options: bool = False,
) -> FlowResult:
    """Shows the Tuya IOT platform login form."""
    if user_input is not None and user_input.get(CONF_COUNTRY_CODE) is not None:
        for country in TUYA_COUNTRIES:
            if country.country_code == user_input[CONF_COUNTRY_CODE]:
                user_input[CONF_COUNTRY_CODE] = country.name
                break

    def_country_name: str | None = None
    try:
        def_country = await flow.hass.async_add_executor_job(
            partial(pycountry.countries.get, alpha_2=flow.hass.config.country)
        )
        if def_country:
            def_country_name = def_country.name
    except:
        pass

    schema: dict[Any, Any] = {
        vol.Required(
            CONF_COUNTRY_CODE,
            default=user_input.get(CONF_COUNTRY_CODE, def_country_name),
        ): vol.In(
            [country.name for country in TUYA_COUNTRIES]
        ),
        vol.Required(
            CONF_ACCESS_ID, default=user_input.get(CONF_ACCESS_ID, "")
        ): str,
        vol.Required(
            CONF_ACCESS_SECRET,
            default=user_input.get(CONF_ACCESS_SECRET, ""),
        ): str,
        vol.Required(
            CONF_USERNAME, default=user_input.get(CONF_USERNAME, "")
        ): str,
        vol.Required(
            CONF_PASSWORD, default=user_input.get(CONF_PASSWORD, "")
        ): str,
    }

    if include_connection_options:
        schema[
            vol.Required(
                CONF_CONNECTION_MODE,
                default=user_input.get(
                    CONF_CONNECTION_MODE,
                    DEFAULT_CONNECTION_MODE,
                ),
            )
        ] = vol.In(CONNECTION_MODES)
        schema[
            vol.Required(
                CONF_SYNC_INTERVAL,
                default=int(
                    user_input.get(CONF_SYNC_INTERVAL, DEFAULT_SYNC_INTERVAL)
                ),
            )
        ] = vol.In(SYNC_INTERVALS)

    return flow.async_show_form(
        step_id="login",
        data_schema=vol.Schema(schema),
        errors=errors,
        description_placeholders=placeholders,
    )


class TuyaBLEOptionsFlow(OptionsFlowWithConfigEntry):
    """Handle a Tuya BLE options flow."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        """Initialize options flow."""
        super().__init__(config_entry)

    def _dlock_identity(self) -> dict | None:
        """Use this entry's saved identity, including when it is not loaded."""
        options = self.config_entry.options
        if options.get("product_id") != DLOCK_PRODUCT_ID:
            return None
        device_id = options.get("device_id")
        address = self.config_entry.data.get(CONF_ADDRESS)
        if not isinstance(device_id, str) or not device_id or not isinstance(address, str):
            return None
        return {"product_id": DLOCK_PRODUCT_ID, "device_id": device_id, "address": address}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the options."""
        if self._dlock_identity() is not None:
            return self.async_show_menu(
                step_id="init", menu_options=["local_unlock", "login"]
            )
        return await self.async_step_login(user_input)

    async def async_step_local_unlock(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Save DLOCK verification locally; never log in, connect or open here."""
        identity = self._dlock_identity()
        if identity is None:
            return self.async_abort(reason="not_dlock")
        errors = {}
        if user_input is not None:
            options = dict(self.config_entry.options)
            value = user_input.get(CONF_DLOCK_SEED, "")
            if isinstance(value, str) and not value.strip():
                # An empty password field preserves the stored value and identity.
                return self.async_create_entry(title=self.config_entry.title, data=options)
            try:
                options[CONF_DLOCK_SEED] = seed_record(value, **identity)
            except ValueError:
                errors[CONF_DLOCK_SEED] = "invalid_dlock_seed"
            else:
                return self.async_create_entry(title=self.config_entry.title, data=options)
        # Never prefill, suggest or echo a secret, including after validation fails.
        return self.async_show_form(
            step_id="local_unlock",
            data_schema=vol.Schema({
                vol.Optional(CONF_DLOCK_SEED): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }),
            errors=errors,
        )

    async def async_step_login(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the Tuya IOT platform login step."""
        errors: dict[str, str] = {}
        placeholders: dict[str, Any] = {}
        credentials: TuyaBLEDeviceCredentials | None = None
        address: str | None = self.config_entry.data.get(CONF_ADDRESS)

        if user_input is not None:
            entry: TuyaBLEData | None = None
            domain_data = self.hass.data.get(DOMAIN)
            if domain_data:
                entry = domain_data.get(self.config_entry.entry_id)
            manager = (
                entry.manager
                if entry
                else HASSTuyaBLEDeviceManager(
                    self.hass, dict(self.config_entry.options)
                )
            )
            login_data = await _try_login(
                manager,
                user_input,
                errors,
                placeholders,
            )
            if login_data:
                manager.data.update(login_data)
                credentials = await manager.get_device_credentials(address, True, True)
                if credentials:
                    options = dict(manager.data)
                    if self._dlock_identity() is not None and CONF_DLOCK_SEED in self.config_entry.options:
                        # A loaded manager may predate a seed saved in options.
                        # Preserve the current bound record during account edits.
                        options[CONF_DLOCK_SEED] = self.config_entry.options[CONF_DLOCK_SEED]
                    options[CONF_CONNECTION_MODE] = user_input.get(
                        CONF_CONNECTION_MODE,
                        DEFAULT_CONNECTION_MODE,
                    )
                    options[CONF_SYNC_INTERVAL] = int(
                        user_input.get(
                            CONF_SYNC_INTERVAL,
                            DEFAULT_SYNC_INTERVAL,
                        )
                    )
                    return self.async_create_entry(
                        title=self.config_entry.title,
                        data=options,
                    )

                errors["base"] = "device_not_registered"

        if user_input is None:
            user_input = {}
            user_input.update(self.config_entry.options)

        return await _show_login_form(
            self,
            user_input,
            errors,
            placeholders,
            include_connection_options=True,
        )


class TuyaBLEConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Tuya BLE."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        super().__init__()
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered_devices: dict[str, BluetoothServiceInfoBleak] = {}
        self._data: dict[str, Any] = {}
        self._manager: HASSTuyaBLEDeviceManager | None = None
        self._get_device_info_error = False

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> FlowResult:
        """Handle the bluetooth discovery step."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        if not self._valid_discovery(discovery_info):
            # Rearm both caches: a raw-only correction can leave all parsed
            # fields unchanged, so clearing just the service match is not
            # enough to pass the Bluetooth manager's duplicate-data guard.
            # Neither API immediately replays the rejected cached packet.
            async_clear_advertisement_history(self.hass, discovery_info.address)
            async_clear_address_from_match_history(self.hass, discovery_info.address)
            return self.async_abort(reason="invalid_discovery_info")
        self._discovery_info = discovery_info
        if self._manager is None:
            self._manager = HASSTuyaBLEDeviceManager(self.hass, self._data)
        await self._manager.build_cache()
        self.context["title_placeholders"] = {
            "name": await get_device_readable_name(
                discovery_info,
                self._manager,
            )
        }
        return await self.async_step_login()

    @callback
    def _valid_discovery(self, discovery_info: BluetoothServiceInfoBleak) -> bool:
        """Validate candidates without changing discovery state or credentials."""
        service_data = (discovery_info.service_data or {}).get(SERVICE_UUID)
        return (
            service_data is not None
            and len(service_data) > 1
            and valid_advertisement(getattr(discovery_info, "raw", None))
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the user step."""
        if self._manager is None:
            self._manager = HASSTuyaBLEDeviceManager(self.hass, self._data)
        await self._manager.build_cache()
        return await self.async_step_login()

    async def async_step_login(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the Tuya IOT platform login step."""
        data: dict[str, Any] | None = None
        errors: dict[str, str] = {}
        placeholders: dict[str, Any] = {}

        if user_input is not None:
            data = await _try_login(
                self._manager,
                user_input,
                errors,
                placeholders,
            )
            if data:
                self._data.update(data)
                return await self.async_step_device()

        if user_input is None:
            user_input = {}
            if self._discovery_info:
                await self._manager.get_device_credentials(
                    self._discovery_info.address,
                    False,
                    True,
                )
            if self._data is None or len(self._data) == 0:
                self._manager.get_login_from_cache()
            if self._data is not None and len(self._data) > 0:
                user_input.update(self._data)

        return await _show_login_form(self, user_input, errors, placeholders)

    async def async_step_device(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the user step to pick discovered device."""
        errors: dict[str, str] = {}

        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            discovery_info = self._discovered_devices[address]
            local_name = await get_device_readable_name(discovery_info, self._manager)
            await self.async_set_unique_id(
                discovery_info.address, raise_on_progress=False
            )
            self._abort_if_unique_id_configured()
            credentials = await self._manager.get_device_credentials(
                discovery_info.address, self._get_device_info_error, True
            )
            self._data[CONF_ADDRESS] = discovery_info.address
            if credentials is None:
                self._get_device_info_error = True
                errors["base"] = "device_not_registered"
            else:
                return self.async_create_entry(
                    title=local_name,
                    data={CONF_ADDRESS: discovery_info.address},
                    options=self._data,
                )

        if discovery := self._discovery_info:
            self._discovered_devices[discovery.address] = discovery
        else:
            current_addresses = self._async_current_ids()
            for discovery in async_discovered_service_info(self.hass):
                if (
                    discovery.address in current_addresses
                    or discovery.address in self._discovered_devices
                    or not self._valid_discovery(discovery)
                ):
                    continue
                self._discovered_devices[discovery.address] = discovery

        if not self._discovered_devices:
            return self.async_abort(reason="no_unconfigured_devices")

        def_address: str
        if user_input:
            def_address = user_input.get(CONF_ADDRESS)
        else:
            def_address = list(self._discovered_devices)[0]

        return self.async_show_form(
            step_id="device",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_ADDRESS,
                        default=def_address,
                    ): vol.In(
                        {
                            service_info.address: await get_device_readable_name(
                                service_info,
                                self._manager,
                            )
                            for service_info in self._discovered_devices.values()
                        }
                    ),
                },
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> TuyaBLEOptionsFlow:
        """Get the options flow for this handler."""
        return TuyaBLEOptionsFlow(config_entry)

"""Passage-mode control for supported locks with product-specific DP33 polarity."""

from __future__ import annotations

import asyncio
import logging

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .button import async_press_dp71_local_unlock, build_local_dp71_command
from .const import DOMAIN
from .devices import (
    PRODUCT_7A4XVBTT,
    PRODUCT_8GZA4O8A,
    PRODUCT_B3AOULUH,
    TuyaBLEData,
    TuyaBLEEntity,
)
from .tuya_ble import TuyaBLEDataPoint, TuyaBLEDataPointType, TuyaBLEDevice

_LOGGER = logging.getLogger(__name__)
DP_PASSAGE_MODE_CANDIDATE = 33
CONFIRM_TIMEOUT_SECONDS = 15
PASSAGE_CONNECT_SETTLE_SECONDS = 0.5
PASSAGE_LA_UNLOCK_DELAY_SECONDS = 0.5
INVERTED_PASSAGE_PRODUCTS = (PRODUCT_7A4XVBTT, PRODUCT_8GZA4O8A)
PASSAGE_PRODUCTS = (PRODUCT_B3AOULUH, *INVERTED_PASSAGE_PRODUCTS)


class TuyaBLEPassageModeSwitch(TuyaBLEEntity, SwitchEntity):
    """Control free-passage mode using each lock family's DP33 polarity."""

    _attr_entity_registry_enabled_default = True

    def __init__(self, hass: HomeAssistant, data: TuyaBLEData) -> None:
        super().__init__(
            hass,
            data.coordinator,
            data.device,
            data.product,
            SwitchEntityDescription(
                key="passage_mode_experimental", name="Modo paso libre"
            ),
            "switch",
        )
        self._attr_is_on: bool | None = None
        self._command_lock = asyncio.Lock()
        self._confirmation: asyncio.Future[bool] | None = None
        self._desired_state: bool | None = None

    def _passage_state(self, dp33_value: bool) -> bool:
        """Interpret DP33 with this product's passage-mode polarity."""
        return (
            not dp33_value
            if self._device.product_id in INVERTED_PASSAGE_PRODUCTS
            else dp33_value
        )

    @property
    def available(self) -> bool:
        """Allow LA-T01 testing before its first BLE DP33 report."""
        if self._device.product_id == PRODUCT_8GZA4O8A:
            # Cloud schema declares DP33, but this unit has not yet reported it
            # over BLE. Let the owner test a write and require a BLE reply.
            dp = self._device.datapoints[DP_PASSAGE_MODE_CANDIDATE]
            return dp is None or dp.type == TuyaBLEDataPointType.DT_BOOL
        lock_state = getattr(self._device, "_cfm_lock_state", None)
        if lock_state is not None and lock_state.get(DP_PASSAGE_MODE_CANDIDATE) is not None:
            return True
        return self._device.datapoints.has_id(
            DP_PASSAGE_MODE_CANDIDATE, TuyaBLEDataPointType.DT_BOOL
        )

    @callback
    def _handle_updates(self, updates: list[TuyaBLEDataPoint]) -> None:
        """Use only reports received from the lock, never the optimistic send cache."""
        for dp in updates:
            if (
                dp.id != DP_PASSAGE_MODE_CANDIDATE
                or dp.type != TuyaBLEDataPointType.DT_BOOL
                or type(dp.value) is not bool
            ):
                continue
            self._attr_is_on = self._passage_state(dp.value)
            self.async_write_ha_state()
            if (
                self._confirmation is not None
                and not self._confirmation.done()
                and dp.value == self._desired_state
            ):
                self._confirmation.set_result(True)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Do not let the optimistically changed datapoint confirm a command."""
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._device.register_callback(self._handle_updates))
        lock_state = getattr(self._device, "_cfm_lock_state", None)
        if lock_state is not None:
            saved = lock_state.get(DP_PASSAGE_MODE_CANDIDATE)
            self._attr_is_on = None if saved is None else self._passage_state(saved)
            return
        dp = self._device.datapoints[DP_PASSAGE_MODE_CANDIDATE]
        if dp is not None and dp.type == TuyaBLEDataPointType.DT_BOOL:
            self._attr_is_on = self._passage_state(bool(dp.value))

    async def _set_mode(self, desired: bool) -> None:
        if self._device.product_id not in PASSAGE_PRODUCTS:
            raise HomeAssistantError("Passage-mode control is unavailable for this lock")
        if self._device.product_id == PRODUCT_8GZA4O8A:
            # Avoid changing DP33 if the required local opening is not ready.
            build_local_dp71_command(self._device)
        dp33_desired = (
            not desired if self._device.product_id in INVERTED_PASSAGE_PRODUCTS else desired
        )

        async with self._command_lock:
            was_disconnected = (
                self._device.product_id in INVERTED_PASSAGE_PRODUCTS
                and not self._device.connected
            )
            dp = self._device.datapoints[DP_PASSAGE_MODE_CANDIDATE]
            if dp is None:
                await self._device.reconnect_and_update()
                dp = self._device.datapoints[DP_PASSAGE_MODE_CANDIDATE]
            if dp is None and self._device.product_id == PRODUCT_8GZA4O8A:
                if not self._device.connected:
                    await self._device.reconnect()
                if not self._device.connected:
                    raise HomeAssistantError(
                        "Lock did not establish a paired BLE connection"
                    )
                dp = self._device.datapoints.get_or_create(
                    DP_PASSAGE_MODE_CANDIDATE,
                    TuyaBLEDataPointType.DT_BOOL,
                    dp33_desired,
                )
            if dp is None or dp.type != TuyaBLEDataPointType.DT_BOOL:
                raise HomeAssistantError("Lock has not reported a Boolean DP33")
            if was_disconnected:
                if not self._device.connected:
                    await self._device.reconnect()
                if not self._device.connected:
                    raise HomeAssistantError(
                        "Lock did not establish a paired BLE connection"
                    )
                await asyncio.sleep(PASSAGE_CONNECT_SETTLE_SECONDS)
            confirmation = asyncio.get_running_loop().create_future()
            self._confirmation = confirmation
            self._desired_state = dp33_desired
            try:
                # set_value changes the transport cache before writing. The
                # callback above accepts only a subsequent device report.
                await dp.set_value(dp33_desired)
                if self._device.product_id == PRODUCT_8GZA4O8A:
                    await asyncio.sleep(PASSAGE_LA_UNLOCK_DELAY_SECONDS)
                    await async_press_dp71_local_unlock(self._device)
                await asyncio.wait_for(confirmation, CONFIRM_TIMEOUT_SECONDS)
            except TimeoutError as err:
                _LOGGER.warning(
                    "%s: No DP33 report confirming passage mode %s",
                    self._device.address,
                    desired,
                )
                raise HomeAssistantError(
                    "No DP33 confirmation received; check the lock physically"
                ) from err
            finally:
                if not confirmation.done():
                    confirmation.cancel()
                self._confirmation = None
                self._desired_state = None

    async def async_turn_on(self, **kwargs) -> None:
        await self._set_mode(True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._set_mode(False)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    data: TuyaBLEData = hass.data[DOMAIN][entry.entry_id]
    if data.device.product_id == "99gv5nmz":
        from .dlock_passage import DLOCKPassageModeSwitch

        async_add_entities([DLOCKPassageModeSwitch(hass, data, entry)])
        return
    if data.device.product_id in PASSAGE_PRODUCTS:
        registry = er.async_get(hass)
        entity_id = registry.async_get_entity_id(
            "switch", DOMAIN, f"{data.device.device_id}-passage_mode_experimental"
        )
        if entity_id is not None:
            registered = registry.async_get(entity_id)
            if registered is not None and registered.disabled_by == er.RegistryEntryDisabler.INTEGRATION:
                registry.async_update_entity(entity_id, disabled_by=None)
        async_add_entities([TuyaBLEPassageModeSwitch(hass, data)])

"""DLOCK-X1 passage control confirmed by the app's V4 DP33 exchange."""

from __future__ import annotations

import asyncio

from homeassistant.exceptions import HomeAssistantError

from .dlock_attempts import UnlockAttempt
from .dlock_controls import async_open_locked, configured_unlock_seed
from .switch import TuyaBLEPassageModeSwitch
from .tuya_ble import TuyaBLEDataPointType
from .tuya_ble.fd50_commands import CONNECT_SETTLE_SECONDS, command_lock, write_dp

CONFIRM_TIMEOUT = 15
MODE_SETTLE_SECONDS = 1.5


class DLOCKPassageModeSwitch(TuyaBLEPassageModeSwitch):
    """Invert automatic lock; state/restoration use only actual DP33 reports."""

    def __init__(self, hass, data, config_entry):
        super().__init__(hass, data)
        self._config_entry = config_entry

    @property
    def available(self) -> bool:
        # The app capture proves DP33 even when status queries return no DPs.
        return True

    def _passage_state(self, dp33_value: bool) -> bool:
        return not dp33_value

    async def _set_mode(self, desired: bool) -> None:
        if self._device.product_id != "99gv5nmz":
            raise HomeAssistantError("Control exclusivo de DLOCK-X1")
        async with command_lock(self._device):
            # Both directions need one opening cycle after the confirmed DP33.
            # Validate this unit before connecting or changing its mode.
            seed = configured_unlock_seed(self._device, self._config_entry)
            if not self._device.connected:
                await self._device.reconnect()
                if not self._device.connected:
                    raise HomeAssistantError("No se pudo conectar con DLOCK-X1")
                await asyncio.sleep(CONNECT_SETTLE_SECONDS)
            confirmation = asyncio.get_running_loop().create_future()
            self._confirmation = confirmation
            self._desired_state = not desired
            try:
                # false disables auto-lock; require a real report before opening.
                await write_dp(
                    self._device, 33, TuyaBLEDataPointType.DT_BOOL,
                    bytes((int(not desired),)),
                )
                await asyncio.wait_for(confirmation, CONFIRM_TIMEOUT)
            except TimeoutError:
                raise HomeAssistantError(
                    "No se confirmó DP33. Comprueba físicamente el modo de la "
                    "cerradura antes de repetir; no se ha reintentado"
                ) from None
            except asyncio.CancelledError:
                raise
            except Exception:
                raise HomeAssistantError(
                    "Falló la comunicación de paso libre. Comprueba físicamente "
                    "la cerradura antes de repetir; no se ha reintentado"
                ) from None
            finally:
                if not confirmation.done():
                    confirmation.cancel()
                self._confirmation = None
                self._desired_state = None
            mode_label = "activado" if desired else "desactivado"
            try:
                with UnlockAttempt(self._device) as attempt:
                    attempt.activate()
                    # DP33 can report before the lock finishes applying its settings.
                    # Keep this unit's command lock while allowing that work to settle.
                    attempt.phase("settling_passage_mode")
                    await asyncio.sleep(MODE_SETTLE_SECONDS)
                    await async_open_locked(self._device, seed, attempt)
            except asyncio.CancelledError:
                raise
            except HomeAssistantError as err:
                raise HomeAssistantError(
                    f"Paso libre está {mode_label}, pero no se confirmó la apertura: "
                    + str(err)
                ) from None
            except Exception:
                raise HomeAssistantError(
                    f"Paso libre está {mode_label}, pero falló la apertura. Comprueba "
                    "físicamente la cerradura antes de repetir; no se ha reintentado"
                ) from None

"""Exercise discovery retry through HA's real Bluetooth manager and matcher."""

import asyncio
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from bleak.backends.device import BLEDevice
from bleak_retry_connector import BleakSlotManager
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.components.bluetooth.manager import HomeAssistantBluetoothManager
from homeassistant.components.bluetooth.match import IntegrationMatcher
import pytest

from custom_components.tuya_ble import config_flow
from custom_components.tuya_ble.tuya_ble import SERVICE_UUID


ADDRESS = "AA:BB:CC:DD:EE:01"
OTHER_ADDRESS = "AA:BB:CC:DD:EE:02"
VALID_RAW = bytes.fromhex("020106030201a2051601a20078")
CORRUPT_RAW = bytes.fromhex("022106030201a2051601a20078")


def service_info(raw, now, address=ADDRESS, service_uuid=SERVICE_UUID):
    """Only raw and time differ between the corrupt and corrected packets."""
    return BluetoothServiceInfoBleak(
        name="New device", address=address, rssi=-100,
        manufacturer_data={}, service_data={service_uuid: b"\x00x"},
        service_uuids=[service_uuid], source="test-scanner",
        device=BLEDevice(address, "New device", {}), advertisement=None,
        connectable=True, time=now, tx_power=None, raw=raw,
    )


@pytest.mark.parametrize("clear_payload_history", [False, True])
def test_raw_only_correction_reaches_discovery_with_both_caches_cleared(
    clear_payload_history,
):
    """The negative control reproduces the old bug in the same real manager."""
    async def run():
        registry = MagicMock()
        registry.flow.async_progress_by_handler.return_value = []
        registry.async_entry_for_domain_unique_id.return_value = None
        hass = SimpleNamespace(config_entries=registry)
        matcher = IntegrationMatcher([
            {"domain": "tuya_ble", "service_data_uuid": SERVICE_UUID, "connectable": True}
        ])
        matcher.async_setup()
        slots = BleakSlotManager()
        # Construction initializes the real caches and duplicate guard. Do not
        # start adapters, timers, storage restoration or Bluetooth management.
        manager = HomeAssistantBluetoothManager(
            hass, matcher, MagicMock(), MagicMock(), slots
        )
        pending = []

        def capture_flow(_hass, domain, context, info, **kwargs):
            assert domain == "tuya_ble"
            assert context["source"] == "bluetooth"
            pending.append(info)

        def new_flow():
            flow = config_flow.TuyaBLEConfigFlow()
            flow.handler = "tuya_ble"
            flow.context = {"source": "bluetooth"}
            flow.hass = hass
            flow._manager = SimpleNamespace(build_cache=AsyncMock())
            flow.async_step_login = AsyncMock(return_value={"step_id": "login"})
            return flow

        # Keep the real API functions and caches on the fixed path. Only the
        # global manager lookup and dispatch to the config-flow runner are
        # supplied by the harness. The control disables just the new API call.
        no_clear = (
            nullcontext() if clear_payload_history else
            patch.object(config_flow, "async_clear_advertisement_history")
        )
        with (
            patch("homeassistant.components.bluetooth.api._get_manager", return_value=manager),
            patch("homeassistant.components.bluetooth.manager.discovery_flow.async_create_flow", side_effect=capture_flow),
            patch.object(config_flow, "get_device_readable_name", AsyncMock(return_value="New device")),
            no_clear,
        ):
            unrelated = service_info(
                VALID_RAW, 1.0, OTHER_ADDRESS,
                "0000180f-0000-1000-8000-00805f9b34fb",
            )
            manager.scanner_adv_received(unrelated)
            assert not pending

            manager.scanner_adv_received(service_info(CORRUPT_RAW, 2.0))
            assert len(pending) == 1
            rejected = new_flow()
            result = await rejected.async_step_bluetooth(pending.pop())
            assert result["reason"] == "invalid_discovery_info"
            rejected._manager.build_cache.assert_not_awaited()
            rejected.async_step_login.assert_not_awaited()
            assert not pending  # Clearing never replays the corrupt packet.

            manager.scanner_adv_received(service_info(VALID_RAW, 3.0))
            if clear_payload_history:
                assert len(pending) == 1  # Produced by HA, not a direct retry.
                accepted = new_flow()
                assert (await accepted.async_step_bluetooth(pending.pop()))["step_id"] == "login"
                assert accepted.unique_id == ADDRESS
            else:
                assert not pending  # The old change-detection guard swallowed it.

            manager.scanner_adv_received(service_info(VALID_RAW, 4.0))
            assert not pending  # Normal duplicate suppression is restored.
            assert manager.async_last_service_info(OTHER_ADDRESS, True) is unrelated
            registry.async_update_entry.assert_not_called()

    asyncio.run(run())

"""Startup refresh cannot block HA or leak failures; controls stay independent."""

import asyncio
import logging
from types import MappingProxyType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bleak_retry_connector import BleakError
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant

from custom_components import tuya_ble as integration
from custom_components.tuya_ble import initial_update
from custom_components.tuya_ble.const import DOMAIN


def test_initial_update_uses_existing_status_query_once():
    device = SimpleNamespace(address="test-lock", update=AsyncMock())
    asyncio.run(initial_update.async_initial_update(device))
    device.update.assert_awaited_once_with()


@pytest.mark.parametrize("error", [BleakError("private-payload"), RuntimeError("private-payload"), TimeoutError()])
def test_background_errors_are_consumed_without_secrets_or_retries(caplog, error):
    device = SimpleNamespace(address="test-lock", update=AsyncMock(side_effect=error))
    with caplog.at_level(logging.WARNING):
        asyncio.run(initial_update.async_initial_update(device))
    device.update.assert_awaited_once()
    assert len(caplog.records) == 1
    assert "Initial BLE update" in caplog.text
    assert "private-payload" not in caplog.text
    assert caplog.records[0].exc_info is None


def test_initial_timeout_cancels_update_and_later_manual_update_still_works(caplog):
    async def run():
        cancelled = asyncio.Event()
        async def waiting():
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        device = SimpleNamespace(address="test-lock", update=AsyncMock(side_effect=waiting))
        with patch.object(initial_update, "INITIAL_UPDATE_TIMEOUT", 0.01):
            await asyncio.wait_for(initial_update.async_initial_update(device), 1)
        assert cancelled.is_set()
        device.update.assert_awaited_once()
        device.update.side_effect = None
        await device.update()
        assert device.update.await_count == 2
    asyncio.run(run())
    assert "timed out" in caplog.text


def test_external_cancellation_is_preserved_without_warning(caplog):
    async def run():
        started = asyncio.Event()
        async def waiting():
            started.set()
            await asyncio.Event().wait()
        device = SimpleNamespace(address="test-lock", update=AsyncMock(side_effect=waiting))
        task = asyncio.create_task(initial_update.async_initial_update(device))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        device.update.assert_awaited_once()
    asyncio.run(run())
    assert not caplog.records


@pytest.mark.parametrize("product", ["b3aouluh", "okkyfgfs", "7a4xvbtt", "8gza4o8a", "99gv5nmz"])
@pytest.mark.parametrize("ending", ["unload", "stop"])
def test_real_ha_setup_does_not_wait_and_cancels_before_device_stop(tmp_path, product, ending):
    async def run():
        hass = HomeAssistant(str(tmp_path))
        hass.config_entries = MagicMock()
        hass.config_entries.async_forward_entry_setups = AsyncMock()
        hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
        entry = ConfigEntry(
            version=1, minor_version=1, domain=DOMAIN, title="test-lock",
            data={CONF_ADDRESS: "AA:BB:CC:DD:EE:01"}, options={},
            source="user", unique_id="test-lock", discovery_keys=MappingProxyType({}),
            subentries_data=None,
        )
        started = asyncio.Event()
        cancelled = asyncio.Event()
        async def waiting():
            # The first status query begins only after platform setup finished.
            hass.config_entries.async_forward_entry_setups.assert_awaited_once()
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        device = SimpleNamespace(
            product_id=product, address="AA:BB:CC:DD:EE:01", uuid="test-uuid",
            device_id="test-id", local_key="test-key", initialize=AsyncMock(),
            update=AsyncMock(side_effect=waiting), stop=AsyncMock(),
        )
        async def stopped():
            assert cancelled.is_set()
            assert device._cfm_initial_update_task is None
        device.stop.side_effect = stopped
        state = MagicMock()
        state.async_load = AsyncMock()
        offline_session = MagicMock()
        offline_session.async_load = AsyncMock()
        with (
            patch.object(integration.bluetooth, "async_ble_device_from_address", return_value=object()),
            patch.object(integration.bluetooth, "async_register_callback", return_value=lambda: None),
            patch.object(integration, "async_track_time_interval", return_value=lambda: None),
            patch.object(integration, "HASSTuyaBLEDeviceManager") as manager,
            patch.object(integration, "TuyaBLEDevice", return_value=device),
            patch.object(integration, "enable_lock_power_saver"),
            patch.object(integration, "TuyaBLECoordinator"),
            patch.object(integration, "get_device_product_info", return_value=object()),
            patch.object(integration, "TuyaBLELockState", return_value=state),
            patch.object(integration, "LA_T01OfflineSession", return_value=offline_session),
        ):
            manager._has_credentials.return_value = True
            assert await integration.async_setup_entry(hass, entry)
            await asyncio.wait_for(started.wait(), 1)
            task = device._cfm_initial_update_task
            # Real HA bookkeeping: this unfinished update is not a startup task.
            await asyncio.wait_for(hass.async_block_till_done(), 1)
            assert not task.done()
            assert task in entry._background_tasks
            if ending == "unload":
                assert await integration.async_unload_entry(hass, entry)
                assert entry.entry_id not in hass.data[DOMAIN]
            else:
                hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
                await asyncio.wait_for(hass.async_block_till_done(), 1)
            assert task.cancelled()
            device.update.assert_awaited_once()
            device.stop.assert_awaited_once()
    asyncio.run(run())


def test_one_slow_lock_does_not_hold_another_initial_update():
    async def run():
        started = asyncio.Event()
        async def waiting():
            started.set()
            await asyncio.Event().wait()
        slow = SimpleNamespace(address="slow", update=AsyncMock(side_effect=waiting))
        fast = SimpleNamespace(address="fast", update=AsyncMock())
        slow._cfm_initial_update_task = asyncio.create_task(initial_update.async_initial_update(slow))
        await started.wait()
        await asyncio.wait_for(initial_update.async_initial_update(fast), 1)
        fast.update.assert_awaited_once()
        assert not slow._cfm_initial_update_task.done()
        await initial_update.async_cancel_initial_update(slow)
        assert slow._cfm_initial_update_task is None
    asyncio.run(run())

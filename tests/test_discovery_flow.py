"""Discovery with real HA flow methods, mocked registry and no network/radio."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import AbortFlow

from custom_components.tuya_ble import config_flow
from custom_components.tuya_ble.tuya_ble import SERVICE_UUID


ADDRESS = "AA:BB:CC:DD:EE:01"
VALID_RAW = bytes.fromhex("020106030201a2051601a20078")
CORRUPT_RAW = bytes.fromhex("022106030201a2051601a20078")


def discovery(address=ADDRESS, raw=VALID_RAW, service_data=None):
    return SimpleNamespace(
        address=address, raw=raw, name=None, device=SimpleNamespace(name=None),
        rssi=-100, connectable=True,
        service_data=service_data if service_data is not None else {SERVICE_UUID: b"\x00x"},
    )


def flow_for(source="bluetooth", entries=()):
    flow = config_flow.TuyaBLEConfigFlow()
    flow.handler = "tuya_ble"
    flow.context = {"source": source}
    registry = MagicMock()
    registry.flow.async_progress_by_handler.return_value = []
    registry.async_entry_for_domain_unique_id.side_effect = lambda domain, uid: next(
        (entry for entry in entries if entry.unique_id == uid), None
    )
    registry.async_entries.return_value = entries
    flow.hass = SimpleNamespace(config_entries=registry)
    return flow


@pytest.mark.parametrize("info", [
    discovery(raw=CORRUPT_RAW), discovery(raw=VALID_RAW[:-1]),
    discovery(service_data={}), discovery(service_data={SERVICE_UUID: b""}),
    discovery(service_data={SERVICE_UUID: b"\x00"}),
])
def test_invalid_discovery_aborts_before_cloud_and_rearms_address(info):
    flow = flow_for()
    with (
        patch.object(config_flow, "async_clear_address_from_match_history") as clear,
        patch.object(config_flow, "async_clear_advertisement_history") as clear_advertisements,
        patch.object(config_flow, "HASSTuyaBLEDeviceManager") as manager,
    ):
        result = asyncio.run(flow.async_step_bluetooth(info))
    assert result["type"] == "abort"
    assert result["reason"] == "invalid_discovery_info"
    clear.assert_called_once_with(flow.hass, info.address)
    clear_advertisements.assert_called_once_with(flow.hass, info.address)
    manager.assert_not_called()
    assert flow._discovery_info is None
    flow.hass.config_entries.async_update_entry.assert_not_called()


@pytest.mark.parametrize("raw", [VALID_RAW, None, b"", bytes.fromhex("03095459")])
def test_new_unnamed_weak_device_can_be_discovered_without_known_credentials(raw):
    flow = flow_for()
    info = discovery(raw=raw)
    flow._manager = SimpleNamespace(build_cache=AsyncMock())
    flow.async_step_login = AsyncMock(return_value={"type": "form", "step_id": "login"})
    with (
        patch.object(config_flow, "async_clear_address_from_match_history") as clear,
        patch.object(config_flow, "async_clear_advertisement_history") as clear_advertisements,
        patch.object(config_flow, "get_device_readable_name", AsyncMock(return_value="New device")),
    ):
        result = asyncio.run(flow.async_step_bluetooth(info))
    assert result["step_id"] == "login"
    assert flow.unique_id == ADDRESS
    assert flow._discovery_info is info
    clear_advertisements.assert_not_called()
    clear.assert_not_called()


def test_valid_packet_after_corruption_can_start_a_new_flow():
    first = flow_for()
    later = flow_for()
    later._manager = SimpleNamespace(build_cache=AsyncMock())
    later.async_step_login = AsyncMock(return_value={"step_id": "login"})
    with (
        patch.object(config_flow, "async_clear_address_from_match_history") as clear,
        patch.object(config_flow, "async_clear_advertisement_history") as clear_advertisements,
        patch.object(config_flow, "get_device_readable_name", AsyncMock(return_value="New device")),
    ):
        assert asyncio.run(first.async_step_bluetooth(discovery(raw=CORRUPT_RAW)))["type"] == "abort"
        assert asyncio.run(later.async_step_bluetooth(discovery()))["step_id"] == "login"
    clear.assert_called_once_with(first.hass, ADDRESS)
    clear_advertisements.assert_called_once_with(first.hass, ADDRESS)


def test_adapter_without_raw_attribute_and_future_product_payload_are_allowed():
    info = discovery(service_data={SERVICE_UUID: b"\x7ffuture-product"})
    del info.raw
    assert flow_for()._valid_discovery(info)


@pytest.mark.parametrize("source", ["ignore", "user", "bluetooth"])
def test_existing_entries_still_abort_without_clearing_match_history(source):
    entry = SimpleNamespace(unique_id=ADDRESS, source=source, state=ConfigEntryState.LOADED)
    flow = flow_for(entries=[entry])
    with (
        patch.object(config_flow, "async_clear_address_from_match_history") as clear,
        patch.object(config_flow, "async_clear_advertisement_history") as clear_advertisements,
        patch.object(config_flow, "HASSTuyaBLEDeviceManager") as manager,
        pytest.raises(AbortFlow, match="already_configured"),
    ):
        asyncio.run(flow.async_step_bluetooth(discovery(raw=CORRUPT_RAW)))
    clear_advertisements.assert_not_called()
    clear.assert_not_called()
    manager.assert_not_called()


def test_manual_picker_filters_corruption_but_keeps_new_devices():
    ignored = SimpleNamespace(unique_id=ADDRESS, source="ignore")
    flow = flow_for(source="user", entries=[ignored])
    new = discovery(address="AA:BB:CC:DD:EE:02")
    legacy = discovery(address="AA:BB:CC:DD:EE:03", raw=None)
    corrupt = discovery(address="AA:BB:CC:DD:EE:04", raw=CORRUPT_RAW)
    unrelated = discovery(address="AA:BB:CC:DD:EE:05", service_data={})
    flow.async_show_form = MagicMock(return_value={"step_id": "device"})
    with (
        patch.object(config_flow, "async_discovered_service_info", return_value=[discovery(), new, legacy, corrupt, unrelated]),
        patch.object(config_flow, "get_device_readable_name", AsyncMock(return_value="Device")),
        patch.object(config_flow, "async_clear_address_from_match_history") as clear,
        patch.object(config_flow, "async_clear_advertisement_history") as clear_advertisements,
    ):
        assert asyncio.run(flow.async_step_device())["step_id"] == "device"
    assert set(flow._discovered_devices) == {new.address, legacy.address}
    clear_advertisements.assert_not_called()
    clear.assert_not_called()  # In particular, do not rediscover unrelated integrations.


def test_manual_picker_without_valid_candidates():
    flow = flow_for(source="user")
    with (
        patch.object(config_flow, "async_discovered_service_info", return_value=[discovery(raw=CORRUPT_RAW)]),
        patch.object(config_flow, "async_clear_address_from_match_history") as clear,
        patch.object(config_flow, "async_clear_advertisement_history") as clear_advertisements,
    ):
        assert asyncio.run(flow.async_step_device())["reason"] == "no_unconfigured_devices"
    clear_advertisements.assert_not_called()
    clear.assert_not_called()

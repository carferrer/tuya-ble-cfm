"""Count confirmed status reads without changing BLE traffic or idle policy."""

import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bleak_retry_connector import BleakError

from custom_components.tuya_ble import connection_policy
from custom_components.tuya_ble.lock_power_saver import enable_lock_power_saver
from custom_components.tuya_ble.tuya_ble import fd50, tuya_ble as transport
from custom_components.tuya_ble.tuya_ble.const import TuyaBLECode
from test_fd50_transport import client_for, device_for


PRODUCTS = ["b3aouluh", "okkyfgfs", "7a4xvbtt", "8gza4o8a", "99gv5nmz"]


def periodic_device(product="8gza4o8a"):
    device = device_for(product)
    enable_lock_power_saver(device)

    async def reconnect():
        device._expected_disconnect = False
        device._client = client_for()
        device._is_paired = True

    device.reconnect = AsyncMock(side_effect=reconnect)
    entry = SimpleNamespace(options={"connection_mode": "periodic_sync", "sync_interval_minutes": 60})
    with patch.object(connection_policy, "async_track_time_interval") as schedule:
        connection_policy.setup_connection_policy(object(), entry, device)
    assert schedule.call_args.args[2] == timedelta(hours=1)
    return device, schedule.call_args.args[1], schedule


async def stop(device):
    idle = device._lock_power_saver_idle_task
    await device.stop()
    if idle is not None:
        await asyncio.gather(idle, return_exceptions=True)


@pytest.mark.parametrize("product", PRODUCTS)
@pytest.mark.parametrize("responses", [(True, True), (False, True), (True, False), (False, False)])
def test_periodic_counter_preserves_reads_schedule_and_idle_window(product, responses):
    async def run():
        device, callback, schedule = periodic_device(product)
        touch = MagicMock(wraps=device._lock_power_saver_touch)
        device._lock_power_saver_touch = touch
        try:
            with patch.object(device, "_send_packet_while_connected", AsyncMock(side_effect=responses)) as send:
                await callback(None)
            assert device._cfm_periodic_sync_attempt_count == 1
            assert device._cfm_periodic_sync_success_count == int(all(responses))
            assert (device._cfm_periodic_sync_last_error is None) == all(responses)
            if not all(responses):
                assert "status response not confirmed" in device._cfm_periodic_sync_last_error
            # Even a first timeout keeps the original second read, not a new retry.
            assert send.await_count == 2
            for call in send.await_args_list:
                assert call.args == (TuyaBLECode.FUN_SENDER_DEVICE_STATUS, b"", 0, True)
            device.reconnect.assert_awaited_once()
            schedule.assert_called_once()
            touch.assert_called_once_with(5.0)
            assert device._lock_power_saver_idle_disconnect_delay == 30
            assert device._lock_power_saver_idle_task is not None
            assert not device._lock_power_saver_idle_task.done()
            assert not device._cfm_activity_detection_enabled
            # An ACK is not evidence that the lock reported new datapoints.
            assert len(device.datapoints) == 0
        finally:
            await stop(device)
    asyncio.run(run())


@pytest.mark.parametrize("power_saver", [False, True])
@pytest.mark.parametrize("response", [False, True])
def test_update_propagates_transport_result_through_power_saver(power_saver, response):
    async def run():
        device = device_for("8gza4o8a")
        device._client, device._is_paired = client_for(), True
        if power_saver:
            enable_lock_power_saver(device)
        try:
            with patch.object(device, "_send_packet_while_connected", AsyncMock(return_value=response)) as send:
                assert await device.update() is response
            send.assert_awaited_once()
        finally:
            if power_saver:
                await stop(device)
    asyncio.run(run())


@pytest.mark.parametrize("when", ["before_connect", "after_connect"])
def test_skipped_send_is_not_confirmation(when):
    async def run():
        device = device_for("8gza4o8a")
        device._expected_disconnect = when == "before_connect"

        async def disconnecting():
            device._expected_disconnect = True

        with (
            patch.object(device, "_ensure_connected", AsyncMock(side_effect=disconnecting)) as connect,
            patch.object(device, "_send_packet_while_connected", AsyncMock()) as send,
        ):
            assert await device.update() is False
        assert connect.await_count == (0 if when == "before_connect" else 1)
        send.assert_not_awaited()
    asyncio.run(run())


def test_real_legacy_response_timeout_is_not_counted():
    async def run():
        device, callback, schedule = periodic_device()
        try:
            with (
                patch.object(device, "_build_packets", return_value=[b"status"]),
                patch.object(device, "_int_send_packet_while_connected", AsyncMock()) as write,
                patch.object(transport, "RESPONSE_WAIT_TIMEOUT", 0.01),
            ):
                await callback(None)
            assert write.await_count == 2
            assert not device._input_expected_responses
            assert device._cfm_periodic_sync_success_count == 0
            assert device._cfm_periodic_sync_last_error.startswith("TimeoutError:")
            device.reconnect.assert_awaited_once()
            schedule.assert_called_once()
        finally:
            await stop(device)
    asyncio.run(run())


def test_real_fd50_response_timeout_is_not_counted_or_retried():
    async def run():
        device, callback, schedule = periodic_device("99gv5nmz")
        try:
            with (
                patch.object(device, "_build_packets", return_value=[b"status"]),
                patch.object(fd50, "RESPONSE_TIMEOUT", 0.01),
            ):
                await callback(None)
            device._client.write_gatt_char.assert_awaited_once()
            assert not device._input_expected_responses
            assert device._cfm_periodic_sync_success_count == 0
            assert device._cfm_periodic_sync_last_error.startswith("TimeoutError:")
            device.reconnect.assert_awaited_once()
            schedule.assert_called_once()
        finally:
            await stop(device)
    asyncio.run(run())


def test_next_scheduled_cycle_recovers_and_clears_error():
    async def run():
        device, callback, schedule = periodic_device()
        try:
            with patch.object(device, "_send_packet_while_connected", AsyncMock(side_effect=[False, True, True, True])) as send:
                await callback(None)
                assert device._cfm_periodic_sync_success_count == 0
                assert device._cfm_periodic_sync_last_error is not None
                # Model the usual idle disconnect before the next hourly tick.
                await device._execute_disconnect()
                device._is_paired = False
                await callback(None)
            assert send.await_count == 4
            assert device._cfm_periodic_sync_attempt_count == 2
            assert device._cfm_periodic_sync_success_count == 1
            assert device._cfm_periodic_sync_last_error is None
            assert device.reconnect.await_count == 2
            schedule.assert_called_once()
        finally:
            await stop(device)
    asyncio.run(run())


def test_existing_exception_path_does_not_add_a_read_or_idle_touch():
    async def run():
        device, callback, schedule = periodic_device()
        device._lock_power_saver_touch = MagicMock()
        try:
            with patch.object(device, "_send_packet_while_connected", AsyncMock(side_effect=BleakError("unreachable"))) as send:
                await callback(None)
            send.assert_awaited_once()
            assert device._cfm_periodic_sync_success_count == 0
            assert "unreachable" in device._cfm_periodic_sync_last_error
            device._lock_power_saver_touch.assert_not_called()
            schedule.assert_called_once()
        finally:
            await stop(device)
    asyncio.run(run())


def test_connected_device_is_skipped_without_counting_a_sync():
    async def run():
        device, callback, _schedule = periodic_device()
        device._client, device._is_paired = client_for(), True
        try:
            with patch.object(device, "update", AsyncMock()) as update:
                await callback(None)
            device.reconnect.assert_not_awaited()
            update.assert_not_awaited()
            assert device._cfm_periodic_sync_attempt_count == 0
            assert device._cfm_periodic_sync_success_count == 0
        finally:
            await stop(device)
    asyncio.run(run())


def test_cancelled_sync_is_not_counted_or_retried():
    async def run():
        device, callback, schedule = periodic_device()
        try:
            with patch.object(device, "_send_packet_while_connected", AsyncMock(side_effect=asyncio.CancelledError)) as send:
                with pytest.raises(asyncio.CancelledError):
                    await callback(None)
            send.assert_awaited_once()
            assert device._cfm_periodic_sync_success_count == 0
            schedule.assert_called_once()
        finally:
            await stop(device)
    asyncio.run(run())


def test_rejected_status_response_is_not_counted():
    async def run():
        device, callback, _schedule = periodic_device()

        async def reject(_packets):
            future = next(iter(device._input_expected_responses.values()))
            future.set_exception(transport.TuyaBLEDeviceError(1))

        try:
            with (
                patch.object(device, "_build_packets", return_value=[b"status"]),
                patch.object(device, "_int_send_packet_while_connected", AsyncMock(side_effect=reject)) as write,
            ):
                await callback(None)
            write.assert_awaited_once()
            assert not device._input_expected_responses
            assert device._cfm_periodic_sync_success_count == 0
            assert device._cfm_periodic_sync_last_error is not None
        finally:
            await stop(device)
    asyncio.run(run())

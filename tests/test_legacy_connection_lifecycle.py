"""Failed handshakes must release proxy slots and respect the battery policy."""

import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bleak.exc import BleakDBusError
from bleak_retry_connector import BleakError

from custom_components.tuya_ble import connection_policy
from custom_components.tuya_ble.lock_power_saver import enable_lock_power_saver
from custom_components.tuya_ble.tuya_ble import tuya_ble as transport
from custom_components.tuya_ble.tuya_ble.const import TuyaBLECode
from test_fd50_transport import TRANSPORT, client_for, device_for


def pair_successfully(device):
    async def send(code, *_args):
        if code == TuyaBLECode.FUN_SENDER_PAIR:
            device._is_paired = True
        return True
    return send


@pytest.mark.parametrize("product", ["b3aouluh", "okkyfgfs", "7a4xvbtt", "8gza4o8a"])
@pytest.mark.parametrize("failure", ["notify", "info_timeout", "info_error", "pair_timeout", "pair_error", "pair_rejected"])
def test_failed_client_is_disconnected_before_replacement(product, failure):
    async def run():
        device = device_for(product)
        failed, replacement = client_for(), client_for()
        calls = 0

        async def connect(*_args, **kwargs):
            nonlocal calls
            calls += 1
            assert kwargs["max_attempts"] == 1
            if calls == 1:
                return failed
            failed.disconnect.assert_awaited_once()
            assert device._client is None and not device._is_paired
            assert not device._expected_disconnect
            return replacement

        if failure == "notify":
            failed.start_notify.side_effect = BleakError("private-payload")

        async def send(code, *args):
            if device._client is failed:
                if code == TuyaBLECode.FUN_SENDER_DEVICE_INFO:
                    if failure == "info_timeout":
                        return False
                    if failure == "info_error":
                        raise BleakError("private-payload")
                if code == TuyaBLECode.FUN_SENDER_PAIR:
                    if failure == "pair_timeout":
                        return False
                    if failure == "pair_error":
                        raise BleakError("private-payload")
                    if failure == "pair_rejected":
                        return True  # A response is not proof of successful pairing.
            return await pair_successfully(device)(code, *args)

        connected = MagicMock()
        device.register_connected_callback(connected)
        with (
            patch(f"{TRANSPORT}.establish_connection", AsyncMock(side_effect=connect)),
            patch.object(device, "_send_packet_while_connected", AsyncMock(side_effect=send)),
        ):
            await device._ensure_connected()
        assert calls == 2
        assert device.connected and device._client is replacement
        assert device._cfm_connection_stage == "ready"
        assert device._cfm_connection_last_error is None
        failed.disconnect.assert_awaited_once()
        replacement.disconnect.assert_not_awaited()
        connected.assert_called_once()
    asyncio.run(run())


def test_failed_cycle_is_bounded_and_later_cycle_can_succeed(caplog):
    async def run():
        device = device_for("b3aouluh")
        clients = [client_for() for _ in range(3)]
        for client in clients:
            client.start_notify.side_effect = BleakError("private-payload")
        with patch(f"{TRANSPORT}.establish_connection", AsyncMock(side_effect=clients)) as connect:
            with pytest.raises(BleakError):
                await device._ensure_connected()
        assert connect.await_count == 3
        assert all(client.disconnect.await_count == 1 for client in clients)
        assert not device.connected and not device._connect_lock.locked()
        assert not device._expected_disconnect
        assert device._cfm_connection_stage == "notifications"
        assert device._cfm_connection_last_error == "BleakError"
        with (
            patch(f"{TRANSPORT}.establish_connection", AsyncMock(return_value=client_for())),
            patch.object(device, "_send_packet_while_connected", AsyncMock(side_effect=pair_successfully(device))),
        ):
            await device._ensure_connected()
        assert device.connected and device._cfm_connection_attempt_count == 1
    asyncio.run(run())
    assert "private-payload" not in caplog.text


def test_radio_failure_has_no_outer_hundred_attempt_loop():
    async def run():
        device = device_for("7a4xvbtt")
        with patch(f"{TRANSPORT}.establish_connection", AsyncMock(side_effect=BleakError())) as connect:
            with pytest.raises(BleakError):
                await device._ensure_connected()
        assert connect.await_count == 3
        assert all(call.kwargs["max_attempts"] == 1 for call in connect.await_args_list)
        assert not device._connect_lock.locked()
    asyncio.run(run())


def test_periodic_connection_has_a_time_budget_and_releases_partial_link():
    async def run():
        device = device_for("b3aouluh")
        client = client_for()
        async def never_respond(*_args):
            await asyncio.Event().wait()
        with (
            patch(f"{TRANSPORT}.establish_connection", AsyncMock(return_value=client)) as connect,
            patch.object(device, "_send_packet_while_connected", AsyncMock(side_effect=never_respond)),
            patch.object(transport, "LEGACY_CONNECTION_TIMEOUT", 0.02),
        ):
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(device.reconnect(), 1)
        connect.assert_awaited_once()
        client.disconnect.assert_awaited_once()
        assert not device.connected and not device._connect_lock.locked()
        assert device._cfm_connection_stage == "device_info"
        assert device._cfm_connection_last_error == "TimeoutError"
    asyncio.run(run())


def test_failed_disconnect_does_not_accumulate_more_proxy_connections():
    async def run():
        device = device_for("b3aouluh")
        client = client_for()
        client.start_notify.side_effect = BleakError()
        async def never_disconnect():
            await asyncio.Event().wait()
        client.disconnect.side_effect = never_disconnect
        with (
            patch(f"{TRANSPORT}.establish_connection", AsyncMock(return_value=client)) as connect,
            patch.object(transport, "CANCEL_CONNECTION_CLEANUP_TIMEOUT", 0.01),
        ):
            with pytest.raises(BleakError):
                await asyncio.wait_for(device._ensure_connected(), 1)
        connect.assert_awaited_once()
        assert not device._connect_lock.locked()
    asyncio.run(run())


def test_late_disconnect_from_old_attempt_cannot_clear_replacement():
    async def run():
        device = device_for("b3aouluh")
        old, replacement = client_for(), client_for()
        device._client, device._is_paired = replacement, True
        changed = MagicMock()
        device.register_connection_status_callback(changed)
        with patch.object(transport.asyncio, "create_task") as create_task:
            device._disconnected(old)
        assert device.connected and device._client is replacement
        changed.assert_not_called()
        create_task.assert_not_called()
    asyncio.run(run())


@pytest.mark.parametrize("product", ["b3aouluh", "99gv5nmz"])
def test_intentional_disconnect_still_notifies_and_clears_pairing(product):
    async def run():
        device = device_for(product)
        client = device._client = client_for()
        device._is_paired = True
        disconnected = MagicMock()
        device.register_disconnected_callback(disconnected)
        async def disconnect():
            device._disconnected(client)
        client.disconnect.side_effect = disconnect
        await device._execute_disconnect()
        assert not device.connected and not device._is_paired
        disconnected.assert_called_once()
    asyncio.run(run())


@pytest.mark.parametrize("error", [BleakError("write failed"), BleakDBusError("org.bluez.Error.Failed", ["write failed"])])
def test_handshake_write_failure_does_not_spawn_parallel_recovery(error):
    async def run():
        device = device_for("b3aouluh")
        with (
            patch.object(device, "_int_send_packets_locked", AsyncMock(side_effect=error)),
            patch.object(transport, "BLEAK_BACKOFF_TIME", 0),
            patch.object(transport.asyncio, "create_task") as create_task,
        ):
            async with device._connect_lock:
                with pytest.raises(BleakError):
                    await device._send_packets_locked([b"packet"])
            create_task.assert_not_called()
    asyncio.run(run())


def test_handshake_disconnect_leaves_recovery_to_its_owner():
    async def run():
        device = device_for("b3aouluh")
        client = device._client = client_for()
        device._is_paired = True
        with patch.object(transport.asyncio, "create_task") as create_task:
            async with device._connect_lock:
                device._disconnected(client)
            create_task.assert_not_called()
        assert not device.connected
    asyncio.run(run())


def test_hourly_policy_and_idle_disconnect_survive_failed_then_successful_cycle():
    async def run():
        device = device_for("b3aouluh")
        enable_lock_power_saver(device)
        entry = SimpleNamespace(options={"connection_mode": "periodic_sync", "sync_interval_minutes": 60})
        with patch.object(connection_policy, "async_track_time_interval") as schedule:
            connection_policy.setup_connection_policy(object(), entry, device)
        callback = schedule.call_args.args[1]
        assert schedule.call_args.args[2] == timedelta(hours=1)
        assert not device._cfm_activity_detection_enabled
        with patch(f"{TRANSPORT}.establish_connection", AsyncMock(side_effect=BleakError())) as connect:
            await callback(None)
        assert connect.await_count == 3
        assert device._lock_power_saver_idle_task is None
        assert device._cfm_periodic_sync_attempt_count == 1
        assert device._cfm_periodic_sync_success_count == 0
        client = client_for()
        with (
            patch(f"{TRANSPORT}.establish_connection", AsyncMock(return_value=client)) as connect,
            patch.object(device, "_send_packet_while_connected", AsyncMock(side_effect=pair_successfully(device))),
        ):
            await callback(None)
        connect.assert_awaited_once()
        assert device._cfm_periodic_sync_success_count == 1
        assert device._lock_power_saver_idle_disconnect_delay == 30
        idle_task = device._lock_power_saver_idle_task
        assert idle_task is not None and not idle_task.done()
        assert device._cfm_connection_mode == "periodic_sync"
        schedule.assert_called_once()  # No retry timer or new wake-up source.
        await device.stop()
        await asyncio.gather(idle_task, return_exceptions=True)
        assert idle_task.done()
        client.disconnect.assert_awaited_once()
    asyncio.run(run())

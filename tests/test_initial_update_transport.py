"""Cancellation must leave no legacy retry loop, response waiter or partial link."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.tuya_ble import initial_update
from custom_components.tuya_ble.tuya_ble import tuya_ble as transport
from custom_components.tuya_ble.tuya_ble.const import TuyaBLECode
from test_fd50_transport import TRANSPORT, client_for, device_for


@pytest.mark.parametrize("product", ["b3aouluh", "okkyfgfs", "7a4xvbtt", "8gza4o8a"])
@pytest.mark.parametrize("stage", ["connect", "notify", "device_info", "pair"])
def test_cancelled_legacy_handshake_is_not_retried_and_can_reconnect(product, stage):
    async def run():
        device = device_for(product)
        client = client_for()
        connect = AsyncMock(return_value=client)
        async def send(code, *args):
            if code == TuyaBLECode.FUN_SENDER_PAIR:
                device._is_paired = True
            return True
        sender = AsyncMock(side_effect=send)
        if stage == "connect":
            connect.side_effect = asyncio.CancelledError
        elif stage == "notify":
            client.start_notify.side_effect = asyncio.CancelledError
        else:
            async def cancelled_send(code, *args):
                if stage == "device_info" or code == TuyaBLECode.FUN_SENDER_PAIR:
                    raise asyncio.CancelledError
                return True
            sender.side_effect = cancelled_send
        with (
            patch(f"{TRANSPORT}.establish_connection", connect),
            patch.object(device, "_send_packet_while_connected", sender),
        ):
            with pytest.raises(asyncio.CancelledError):
                await device._ensure_connected()
            connect.assert_awaited_once()
            assert not device._connect_lock.locked()
            assert device._client is None and not device.connected
            assert not device._expected_disconnect
            assert client.disconnect.await_count == (stage != "connect")
            connect.side_effect = None
            client.start_notify.side_effect = None
            sender.side_effect = send
            await device._ensure_connected()
            assert device.connected
    asyncio.run(run())


def test_timeout_can_interrupt_real_legacy_connect_loop(caplog):
    async def run():
        device = device_for("b3aouluh")
        cancelled = asyncio.Event()
        async def connecting(*args, **kwargs):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        with (
            patch(f"{TRANSPORT}.establish_connection", AsyncMock(side_effect=connecting)) as connect,
            patch.object(initial_update, "INITIAL_UPDATE_TIMEOUT", 0.05),
        ):
            await asyncio.wait_for(initial_update.async_initial_update(device), 1)
        assert cancelled.is_set()
        connect.assert_awaited_once()
        assert not device._connect_lock.locked()
    asyncio.run(run())
    assert "timed out" in caplog.text


@pytest.mark.parametrize("product", ["b3aouluh", "99gv5nmz"])
@pytest.mark.parametrize("stage", ["write", "response"])
def test_cancellation_removes_request_waiter_without_resending(product, stage):
    async def run():
        device = device_for(product)
        client = device._client = client_for()
        device._is_paired = True
        device._build_packets = MagicMock(return_value=[b"test-packet"])
        started = asyncio.Event()
        async def write(*args, **kwargs):
            started.set()
            if stage == "write":
                await asyncio.Event().wait()
        client.write_gatt_char.side_effect = write
        with (
            patch.object(device, "_reconnect", new_callable=AsyncMock) as reconnect,
            patch.object(device, "_resend_packets", new_callable=AsyncMock) as resend,
        ):
            task = asyncio.create_task(device._send_packet_while_connected(
                TuyaBLECode.FUN_SENDER_DEVICE_STATUS, b"", 0, True,
            ))
            await started.wait()
            assert device._input_expected_responses
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert not device._input_expected_responses
            assert not device._operation_lock.locked()
            reconnect.assert_not_called()
            resend.assert_not_called()
            client.write_gatt_char.assert_awaited_once()
            assert device.connected  # Don't disconnect an already authenticated link.
    asyncio.run(run())


def test_partial_connection_cleanup_has_its_own_time_limit():
    async def run():
        device = device_for("b3aouluh")
        client = client_for()
        client.start_notify.side_effect = asyncio.CancelledError
        async def disconnect():
            await asyncio.Event().wait()
        client.disconnect.side_effect = disconnect
        with (
            patch(f"{TRANSPORT}.establish_connection", AsyncMock(return_value=client)),
            patch.object(transport, "CANCEL_CONNECTION_CLEANUP_TIMEOUT", 0.01),
        ):
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(device._ensure_connected(), 1)
        assert device._client is None
        assert not device._connect_lock.locked()
        assert not device._expected_disconnect
        client.disconnect.assert_awaited_once()
    asyncio.run(run())

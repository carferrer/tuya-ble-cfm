"""DLOCK passage changes open once after confirmation, with per-unit seeds."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError

from custom_components.tuya_ble.dlock_controls import DLOCKUnlockTestButton
from custom_components.tuya_ble.dlock_unlock import CONF_DLOCK_SEED, build_command, seed_record
from custom_components.tuya_ble.tuya_ble import fd50_commands
from custom_components.tuya_ble.tuya_ble.const import TuyaBLEDataPointType as DP
from test_dlock_controls import CONTROLS, local_unlock_entity, reply_to
from test_dlock_passage import MODULE, entity_for, report


@pytest.fixture(autouse=True)
def skip_wall_clock_pauses():
    with patch(f"{MODULE}.asyncio.sleep", new_callable=AsyncMock):
        yield


def passage_for(tmp_path, unit=1):
    opening, _, callbacks, unsubscribe = local_unlock_entity(
        tmp_path, unit, seed=f"{unit:04x}6162636465666768{unit:02x}",
    )
    entity = entity_for()
    entity._device = opening._device
    entity._config_entry = opening._config_entry
    return entity, callbacks, unsubscribe


@pytest.mark.parametrize("unit", [1, 2, 3])
@pytest.mark.parametrize("desired", [False, True])
def test_own_seed_after_real_dp33_confirmation_and_one_open(tmp_path, unit, desired):
    async def run():
        entity, callbacks, unsubscribe = passage_for(tmp_path, unit)
        device = entity._device
        listener = MagicMock()
        device._dlock_open_listeners = [listener]
        mode_sent = asyncio.Event()
        settling = asyncio.Event()
        release_settle = asyncio.Event()
        async def settle(seconds):
            assert seconds == 1.5
            assert entity.is_on is desired
            assert device._dlock_command_lock.locked()
            settling.set()
            await release_settle.wait()
        async def send_mode(*args):
            mode_sent.set()  # Transport ACK alone must not open.
        async def send_open(dev, dp, kind, command):
            assert dev is device and dp == 71 and kind == DP.DT_RAW
            assert entity.is_on is desired
            assert device._dlock_command_lock.locked()
            seed = bytes.fromhex(entity._config_entry.options[CONF_DLOCK_SEED]["seed"])
            assert command == build_command(seed, 1_800_000_000)
            callbacks[0]([SimpleNamespace(id=71, type=DP.DT_RAW, value=reply_to(command))])
        with (
            patch(f"{MODULE}.write_dp", AsyncMock(side_effect=send_mode)) as mode,
            patch(f"{CONTROLS}.write_dp", AsyncMock(side_effect=send_open)) as opening,
            patch(f"{CONTROLS}.time.time", return_value=1_800_000_000),
            patch(f"{MODULE}.asyncio.sleep", AsyncMock(side_effect=settle)) as pause,
        ):
            task = asyncio.create_task(entity.async_turn_on() if desired else entity.async_turn_off())
            await mode_sent.wait()
            opening.assert_not_awaited()
            pause.assert_not_awaited()
            report(entity, not desired)
            await asyncio.wait_for(settling.wait(), 1)
            opening.assert_not_awaited()
            assert device._dlock_dp71_attempts[0]["phase"] == "settling_passage_mode"
            release_settle.set()
            await asyncio.wait_for(task, 1)
        pause.assert_awaited_once_with(1.5)
        mode.assert_awaited_once_with(device, 33, DP.DT_BOOL, bytes((int(not desired),)))
        opening.assert_awaited_once()
        listener.assert_called_once()
        unsubscribe.assert_called_once()
        assert device._dlock_dp71_last_result == {"status": "confirmed", "response_code": 0}
        assert len(device._dlock_dp71_attempts) == 1
        assert device._dlock_dp71_attempts[0]["status"] == "confirmed"
        assert not device._dlock_command_lock.locked()
    asyncio.run(run())


@pytest.mark.parametrize("problem", ["missing", "malformed", "other_unit"])
@pytest.mark.parametrize("desired", [False, True])
def test_invalid_seed_does_not_connect_or_change_mode(tmp_path, problem, desired):
    entity, _, _ = passage_for(tmp_path)
    options = entity._config_entry.options
    if problem == "missing":
        options.clear()
    elif problem == "malformed":
        options[CONF_DLOCK_SEED]["seed"] = "not-a-seed"
    else:
        options[CONF_DLOCK_SEED]["device_id"] = "different-lock"
    entity._device.connected = False
    with (
        patch(f"{MODULE}.write_dp", new_callable=AsyncMock) as mode,
        patch(f"{CONTROLS}.write_dp", new_callable=AsyncMock) as opening,
    ):
        with pytest.raises(HomeAssistantError, match="seed"):
            asyncio.run(entity.async_turn_on() if desired else entity.async_turn_off())
    mode.assert_not_awaited()
    opening.assert_not_awaited()
    entity._device.reconnect.assert_not_awaited()


def test_deactivation_without_seed_preserves_mode_and_sends_nothing(tmp_path):
    entity, _, _ = passage_for(tmp_path)
    entity._attr_is_on = True
    entity._config_entry.options.clear()
    with (
        patch(f"{MODULE}.write_dp", new_callable=AsyncMock) as mode,
        patch(f"{CONTROLS}.write_dp", new_callable=AsyncMock) as opening,
    ):
        with pytest.raises(HomeAssistantError, match="seed"):
            asyncio.run(entity.async_turn_off())
    mode.assert_not_awaited()
    opening.assert_not_awaited()
    assert entity.is_on is True



@pytest.mark.parametrize("problem", ["timeout", "transport", "cancel"])
@pytest.mark.parametrize("desired", [False, True])
def test_dp33_failure_never_opens(tmp_path, problem, desired):
    entity, _, _ = passage_for(tmp_path)
    error = {"timeout": None, "transport": RuntimeError("private-value"),
             "cancel": asyncio.CancelledError()}[problem]
    with (
        patch(f"{MODULE}.write_dp", AsyncMock(side_effect=error)) as mode,
        patch(f"{MODULE}.CONFIRM_TIMEOUT", 0.001),
        patch(f"{CONTROLS}.write_dp", new_callable=AsyncMock) as opening,
    ):
        with pytest.raises((HomeAssistantError, asyncio.CancelledError)) as caught:
            asyncio.run(entity.async_turn_on() if desired else entity.async_turn_off())
    assert "private-value" not in str(caught.value)
    mode.assert_awaited_once()
    opening.assert_not_awaited()
    assert not entity._device._dlock_command_lock.locked()


@pytest.mark.parametrize("problem", ["timeout", "reject", "transport", "cancel"])
@pytest.mark.parametrize("desired", [False, True])
def test_dp71_failure_keeps_confirmed_passage_and_does_not_retry(tmp_path, problem, desired):
    entity, callbacks, unsubscribe = passage_for(tmp_path)
    async def mode(*args):
        report(entity, not desired)
    async def opening(dev, dp, kind, command):
        if problem == "reject":
            callbacks[0]([SimpleNamespace(id=71, type=DP.DT_RAW, value=reply_to(command, 1))])
        elif problem == "transport":
            raise RuntimeError("private-value")
        elif problem == "cancel":
            raise asyncio.CancelledError()
    with (
        patch(f"{MODULE}.write_dp", AsyncMock(side_effect=mode)) as send_mode,
        patch(f"{CONTROLS}.write_dp", AsyncMock(side_effect=opening)) as send_open,
        patch(f"{CONTROLS}.UNLOCK_TIMEOUT", 0.001),
    ):
        with pytest.raises((HomeAssistantError, asyncio.CancelledError)) as caught:
            asyncio.run(entity.async_turn_on() if desired else entity.async_turn_off())
    if problem != "cancel":
        assert ("Paso libre está activado" if desired else "Paso libre está desactivado") in str(caught.value)
    assert "private-value" not in str(caught.value)
    send_mode.assert_awaited_once()
    send_open.assert_awaited_once()
    assert entity.is_on is desired
    assert entity._confirmation is None
    unsubscribe.assert_called_once()
    assert not entity._device._dlock_command_lock.locked()
    assert entity._device._dlock_dp71_attempts[0]["status"] != "confirmed"


def test_same_unit_commands_wait_and_other_unit_remains_independent(tmp_path):
    async def run():
        first, callbacks, _ = passage_for(tmp_path, 1)
        second, other_callbacks, _ = passage_for(tmp_path, 2)
        mode_sent = asyncio.Event()
        async def mode(device, *args):
            if device is first._device:
                mode_sent.set()
            else:
                report(second, False)
        opened = []
        async def opening(device, dp, kind, command):
            opened.append(device)
            cb = callbacks if device is first._device else other_callbacks
            cb[0]([SimpleNamespace(id=71, type=DP.DT_RAW, value=reply_to(command))])
        with (
            patch(f"{MODULE}.write_dp", AsyncMock(side_effect=mode)),
            patch(f"{CONTROLS}.write_dp", AsyncMock(side_effect=opening)),
        ):
            first_task = asyncio.create_task(first.async_turn_on())
            await mode_sent.wait()
            button = asyncio.create_task(DLOCKUnlockTestButton.async_press(first))
            await asyncio.wait_for(second.async_turn_on(), 1)
            assert opened == [second._device]
            assert not button.done()
            report(first, False)
            await asyncio.wait_for(asyncio.gather(first_task, button), 1)
            assert opened == [second._device, first._device, first._device]
        assert not first._device._dlock_command_lock.locked()
        assert not second._device._dlock_command_lock.locked()
    asyncio.run(run())


def test_seed_is_bound_to_each_entry_and_not_a_model_default(tmp_path):
    first, _, _ = passage_for(tmp_path, 1)
    second, _, _ = passage_for(tmp_path, 2)
    first._config_entry.options[CONF_DLOCK_SEED] = seed_record(
        "0002616263646566676802", "99gv5nmz", second._device.device_id, second._device.address,
    )
    with patch(f"{MODULE}.write_dp", new_callable=AsyncMock) as mode:
        with pytest.raises(HomeAssistantError, match="seed"):
            asyncio.run(first.async_turn_on())
    mode.assert_not_awaited()


@pytest.mark.parametrize("connected", [False, True])
@pytest.mark.parametrize("desired", [False, True])
def test_passage_waits_after_connection_and_again_after_confirmed_mode(tmp_path, connected, desired):
    entity, callbacks, _ = passage_for(tmp_path)
    device = entity._device
    device.connected = connected
    order = []
    async def connect():
        order.append("connect")
        device.connected = True
    async def settle(seconds):
        assert seconds == 1.5
        order.append("settle")
    async def send(dev, code, payload, response_to, expect_response, **kwargs):
        dp_id = payload[5]
        order.append(dp_id)
        if dp_id == 33:
            report(entity, not desired)
        elif dp_id == 71:
            callbacks[0]([SimpleNamespace(id=71, type=DP.DT_RAW, value=reply_to(payload[9:]))])
        else:
            pytest.fail("Unexpected DP")
    device.reconnect.side_effect = connect
    with (
        patch.object(fd50_commands, "send_packet", AsyncMock(side_effect=send)),
        patch.object(fd50_commands.asyncio, "sleep", AsyncMock(side_effect=settle)) as pause,
    ):
        asyncio.run(entity.async_turn_on() if desired else entity.async_turn_off())
    assert order == ([33, "settle", 71] if connected else ["connect", "settle", 33, "settle", 71])
    assert pause.await_count == 1 + int(not connected)
    assert device.reconnect.await_count == int(not connected)
    assert device._dlock_dp71_last_result["status"] == "confirmed"


@pytest.mark.parametrize("desired", [False, True])
def test_cancel_during_mode_settling_keeps_mode_without_opening(tmp_path, desired):
    entity, _, _ = passage_for(tmp_path)
    async def mode(*args):
        report(entity, not desired)
    with (
        patch(f"{MODULE}.write_dp", AsyncMock(side_effect=mode)) as send_mode,
        patch(f"{MODULE}.asyncio.sleep", AsyncMock(side_effect=asyncio.CancelledError)),
        patch(f"{CONTROLS}.write_dp", new_callable=AsyncMock) as opening,
    ):
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(entity.async_turn_on() if desired else entity.async_turn_off())
    send_mode.assert_awaited_once()
    opening.assert_not_awaited()
    assert entity.is_on is desired
    assert not entity._device._dlock_command_lock.locked()
    attempt = entity._device._dlock_dp71_attempts[0]
    assert attempt["status"] == "cancelled"
    assert attempt["phase"] == "settling_passage_mode"

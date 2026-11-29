"""Passage mode transition events for implemented families, without control writes."""

import asyncio
from types import SimpleNamespace

import pytest

from test_alarm_events import DPType, FakeEvent, FakeStore, load_code

FAMILIES = [
    ("b3aouluh", True),
    ("7a4xvbtt", False),
    ("8gza4o8a", False),
    ("99gv5nmz", False),
]


def make_event(product, initial=None, unit="unit"):
    namespace = {
        "DOMAIN": "tuya_ble",
        "PRODUCT_B3AOULUH": "b3aouluh",
        "PRODUCT_7A4XVBTT": "7a4xvbtt",
        "PRODUCT_8GZA4O8A": "8gza4o8a",
        "PRODUCT_99GV5NMZ": "99gv5nmz",
        "TuyaBLEDataPointType": DPType,
        "EventEntity": FakeEvent,
        "Store": FakeStore,
        "callback": lambda fn: fn,
        "get_device_info": lambda device: {},
    }
    load_code("access.py", namespace)
    load_code("event.py", namespace)
    listeners = []
    device = SimpleNamespace(
        product_id=product, device_id=unit,
        datapoints={33: None if initial is None else dp(initial)},
        _cfm_received_dp_events=[],
        register_callback=lambda cb: (listeners.append(cb), lambda: listeners.remove(cb))[1],
    )
    return namespace["TuyaBLEAccessEvent"]({}, SimpleNamespace(entry_id=unit), device)


def dp(value, kind=DPType.DT_BOOL, dp_id=33):
    return SimpleNamespace(id=dp_id, type=kind, value=value, timestamp=1800000000)


@pytest.mark.parametrize("product,enabled", FAMILIES)
def test_both_confirmed_transitions_emit_once_with_distinct_ids(product, enabled):
    entity = make_event(product, not enabled)
    asyncio.run(entity.async_added_to_hass())
    assert "passage_mode_enabled" in entity._attr_event_types
    assert "passage_mode_disabled" in entity._attr_event_types
    entity._handle_updates([dp(enabled), dp(enabled), dp(not enabled), dp(not enabled)])
    assert len(entity.emitted) == 2
    kind, payload = entity.emitted[0]
    assert kind == "passage_mode_enabled"
    assert payload == {
        "event_type_id": 33, "method": "passage_mode", "dp_id": 33,
        "event_time": payload["received_at"],
        "received_at": payload["received_at"], "recovered": False,
    }
    kind, payload = entity.emitted[1]
    assert kind == "passage_mode_disabled"
    assert payload == {
        "event_type_id": 3300, "method": "passage_mode", "dp_id": 33,
        "event_time": payload["received_at"],
        "received_at": payload["received_at"], "recovered": False,
    }
    entity._handle_updates([dp(enabled)])
    assert len(entity.emitted) == 3


@pytest.mark.parametrize("product,enabled", FAMILIES)
@pytest.mark.parametrize("initial_enabled", [False, True])
def test_startup_and_reload_never_emit(product, enabled, initial_enabled):
    initial = enabled if initial_enabled else not enabled
    for _ in range(2):
        entity = make_event(product, initial)
        asyncio.run(entity.async_added_to_hass())
        entity._handle_updates([dp(initial), dp(initial)])
        assert entity._passage_mode is initial_enabled
        assert not entity.emitted


@pytest.mark.parametrize("product,enabled", FAMILIES)
@pytest.mark.parametrize("first_enabled", [False, True])
def test_unknown_initial_state_is_only_baseline(product, enabled, first_enabled):
    entity = make_event(product)
    asyncio.run(entity.async_added_to_hass())
    first = enabled if first_enabled else not enabled
    entity._handle_updates([dp(first), dp(first)])
    assert not entity.emitted
    entity._handle_updates([dp(not first)])
    assert len(entity.emitted) == 1
    assert entity.emitted[0][0] == ("passage_mode_disabled" if first_enabled else "passage_mode_enabled")


@pytest.mark.parametrize("product,enabled", FAMILIES)
def test_outgoing_cache_changes_do_not_emit_without_device_report(product, enabled):
    entity = make_event(product, not enabled)
    asyncio.run(entity.async_added_to_hass())
    entity._device.datapoints[33].value = enabled
    assert not entity.emitted
    assert entity._passage_mode is False
    entity._handle_updates([dp(enabled)])
    assert len(entity.emitted) == 1
    entity._device.datapoints[33].value = not enabled
    assert len(entity.emitted) == 1
    entity._handle_updates([dp(not enabled)])
    assert entity.emitted[-1][0] == "passage_mode_disabled"


@pytest.mark.parametrize("product,enabled", FAMILIES)
def test_invalid_dp33_and_alarm_cannot_emit_passage_event(product, enabled):
    entity = make_event(product, not enabled)
    asyncio.run(entity.async_added_to_hass())
    entity._handle_updates([
        dp(int(enabled)), dp(str(enabled)), dp(None),
        dp(enabled, DPType.DT_ENUM), dp(0, DPType.DT_ENUM, 21),
    ])
    assert not entity.emitted
    assert entity._passage_mode is False
    entity._handle_updates([dp(enabled)])
    assert len(entity.emitted) == 1


@pytest.mark.parametrize("product", ["okkyfgfs", "unsupported"])
def test_unimplemented_products_do_not_gain_passage_events(product):
    entity = make_event(product, False)
    asyncio.run(entity.async_added_to_hass())
    entity._handle_updates([dp(True), dp(False), dp(True)])
    assert "passage_mode_enabled" not in entity._attr_event_types
    assert "passage_mode_disabled" not in entity._attr_event_types
    assert not entity.emitted


@pytest.mark.parametrize("product,enabled", FAMILIES)
def test_events_do_not_cross_between_same_product_units(product, enabled):
    units = [make_event(product, not enabled, f"unit-{n}") for n in range(3)]
    for entity in units:
        asyncio.run(entity.async_added_to_hass())
    units[1]._handle_updates([dp(enabled)])
    assert [len(entity.emitted) for entity in units] == [0, 1, 0]
    units[1]._handle_updates([dp(not enabled)])
    assert [len(entity.emitted) for entity in units] == [0, 2, 0]
    assert len({entity._attr_unique_id for entity in units}) == 3


@pytest.mark.parametrize("product,enabled", FAMILIES)
@pytest.mark.parametrize("initial_enabled", [False, True])
def test_transitions_during_async_store_load_keep_order_without_duplicates(product, enabled, initial_enabled):
    first = enabled if initial_enabled else not enabled
    entity = make_event(product, first)
    entity._store.on_load = lambda: entity._handle_updates([
        dp(not first), dp(not first), dp(first), dp(first), dp(not first),
    ])
    asyncio.run(entity.async_added_to_hass())
    event_a = "passage_mode_disabled" if initial_enabled else "passage_mode_enabled"
    event_b = "passage_mode_enabled" if initial_enabled else "passage_mode_disabled"
    assert [kind for kind, _ in entity.emitted] == [event_a, event_b, event_a]
    entity._handle_updates([dp(not first)])
    assert len(entity.emitted) == 3
    assert not entity._pending_passage_transitions


@pytest.mark.parametrize("product,enabled", FAMILIES)
@pytest.mark.parametrize("saved_enabled", [False, True])
def test_confirmed_saved_baseline_wins_over_cache_without_emitting_on_restore(
    product, enabled, saved_enabled,
):
    saved_value = enabled if saved_enabled else not enabled
    entity = make_event(product, not saved_value)
    entity._device._cfm_lock_state = SimpleNamespace(get=lambda dp_id: saved_value)
    asyncio.run(entity.async_added_to_hass())
    assert entity._passage_mode is saved_enabled
    assert not entity.emitted
    entity._handle_updates([dp(not saved_value), dp(not saved_value)])
    assert len(entity.emitted) == 1
    assert entity.emitted[0][0] == ("passage_mode_disabled" if saved_enabled else "passage_mode_enabled")


def test_disabled_id_is_unique_and_existing_ids_are_unchanged():
    ns = {"DOMAIN": "tuya_ble"}
    load_code("access.py", ns)
    assert list(ns["ACCESS_RECORD_TYPES"]) == [12, 13, 14, 15, 19, 55, 62, 63]
    assert ns["DP_PASSAGE_MODE"] == 33
    assert ns["EVENT_PASSAGE_MODE_DISABLED_ID"] == 3300
    assert 3300 not in {*ns["ACCESS_RECORD_TYPES"], 33, *range(2100, 2113)}

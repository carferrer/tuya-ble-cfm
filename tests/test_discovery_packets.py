"""Packet regressions use synthetic identities, without HA or radio access."""

import importlib.util
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1] / "custom_components/tuya_ble/discovery.py"
SPEC = importlib.util.spec_from_file_location("tuya_discovery_packets", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
valid_advertisement = MODULE.valid_advertisement


def ad(kind, value):
    return bytes((len(value) + 1, kind)) + value


TUYA = ad(0x16, b"\x01\xa2\x01" + bytes(range(15)))


@pytest.mark.parametrize("raw", [
    None, b"", TUYA, bytes.fromhex("020106030201a2") + TUYA,
    ad(0x09, "Nueva cerradura".encode()) + TUYA,
    ad(0xFF, bytes.fromhex("d007")) + TUYA,
    ad(0x09, b"TY"),  # Scan response: service data may be in HA's cache.
    ad(0x30, b"future-format") + TUYA,  # Unknown AD types are not a blacklist.
    TUYA + bytes(8),
    TUYA + b"\x00\xff",  # Zero length terminates significant data.
    ad(0x03, b""),  # Empty complete UUID list is legal.
    ad(0x16, bytes(2)), ad(0x20, bytes(4)), ad(0x21, bytes(16)),
    ad(0x05, bytes(8)), ad(0x07, bytes(32)),
    ad(0x09, bytes(80)) + TUYA,  # Do not impose legacy 31-byte limits.
])
def test_valid_advertisements_and_legacy_adapters(raw):
    assert valid_advertisement(raw)


@pytest.mark.parametrize("raw", [
    b"\x01",  # Missing AD type.
    b"\x05\x09TY",  # Truncated name.
    TUYA[:-1],  # Truncated Tuya service data.
    TUYA + b"\x08",  # Valid Tuya data does not excuse a corrupt tail.
    bytes.fromhex("022106030201a2") + TUYA,
    # Observed corruption shape: Flags type 0x01 became service-data type 0x21.
    # Its one-byte value cannot contain a 128-bit UUID. Payload is synthetic.
    ad(0x03, b"\x01"), ad(0x05, bytes(3)), ad(0x07, bytes(15)),
    ad(0x14, bytes(3)), ad(0x15, bytes(17)), ad(0x1F, bytes(2)),
    ad(0x16, bytes(1)), ad(0x20, bytes(3)), ad(0x21, bytes(15)),
    ad(0xFF, bytes(1)),
])
def test_corrupt_packets_are_rejected(raw):
    assert not valid_advertisement(raw)


def test_every_nonempty_truncation_of_a_service_field_is_rejected():
    for end in range(1, len(TUYA)):
        assert not valid_advertisement(TUYA[:end])


def test_packets_are_independent_after_corruption():
    assert not valid_advertisement(bytes.fromhex("022106") + TUYA)
    assert valid_advertisement(bytes.fromhex("020106") + TUYA)

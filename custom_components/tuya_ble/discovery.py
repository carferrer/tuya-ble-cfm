"""Conservative validation of raw Bluetooth advertising data.

Validate Bluetooth framing, not device identity or Tuya product IDs. In
particular, a missing name, an unfamiliar MAC or a weak signal is not evidence
of corruption. Adapters which do not expose raw data retain their existing
discovery behavior.
"""

# Bluetooth Core Specification Supplement, Part A, sections 1.1 and 1.11.
# Unknown AD types are deliberately allowed for forward compatibility.
_UUID_LIST_WIDTHS = {
    0x02: 2, 0x03: 2,  # Incomplete/complete 16-bit UUID lists
    0x04: 4, 0x05: 4,  # Incomplete/complete 32-bit UUID lists
    0x06: 16, 0x07: 16,  # Incomplete/complete 128-bit UUID lists
    0x14: 2, 0x15: 16, 0x1F: 4,  # Service solicitation UUID lists
}
_SERVICE_UUID_WIDTHS = {0x16: 2, 0x20: 4, 0x21: 16}


def valid_advertisement(raw: bytes | None) -> bool:
    """Reject demonstrably malformed AD structures, without product filters.

    Raw data is the AD byte sequence, not a link-layer packet with a header or
    CRC. Each structure is length/type/value; length includes the type byte.
    A zero length terminates significant data (the remainder is padding).
    Empty complete UUID lists and UUID-only service-data fields are legal.
    """
    if not raw:
        return True

    offset = 0
    while offset < len(raw):
        length = raw[offset]
        if length == 0:
            return True
        end = offset + 1 + length
        if end > len(raw):
            return False
        ad_type = raw[offset + 1]
        data_length = length - 1
        if width := _UUID_LIST_WIDTHS.get(ad_type):
            if data_length % width:
                return False
        if width := _SERVICE_UUID_WIDTHS.get(ad_type):
            if data_length < width:
                return False
        if ad_type == 0xFF and data_length < 2:  # Company identifier
            return False
        offset = end
    return True

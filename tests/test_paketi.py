"""Unit testi za dekodiranje paketov (recorder/paketi.py)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "recorder"))

from paketi import crc16, unstuff_bytes


def test_crc16_empty():
    assert crc16(b"") == 0xFFFF


def test_crc16_modbus_vector():
    # Standardni Modbus CRC-16 testni vektor.
    assert crc16(b"123456789") == 0x4B37


def test_crc16_short_payload():
    assert crc16(b"\x01\x02\x03\x04") == 0x2BA1


def test_unstuff_no_escape():
    assert unstuff_bytes(b"\x01\x02\x03") == b"\x01\x02\x03"


def test_unstuff_single_escape():
    # 0xFE označi, da naslednji byte XOR-amo z 0xFE.
    assert unstuff_bytes(b"\xFE\x01") == bytes([0x01 ^ 0xFE])


def test_unstuff_mixed():
    raw = b"\x10\xFE\x02\x20\xFE\x05"
    expected = bytes([0x10, 0x02 ^ 0xFE, 0x20, 0x05 ^ 0xFE])
    assert unstuff_bytes(raw) == expected

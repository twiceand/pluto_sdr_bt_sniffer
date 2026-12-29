# SPDX-License-Identifier: Apache-2.0
"""The 64-byte ble-adv-rx record format and independent host checks."""

from dataclasses import dataclass
from struct import Struct


RECORD = Struct("<BBBBIQI42s2s")
DATA, STATUS, RX_BAD_CRC = 1, 2, 3
CHANNELS = (37, 38, 39)
ADV_TYPES = {0: "ADV_IND", 1: "ADV_DIRECT_IND", 2: "ADV_NONCONN_IND",
             4: "SCAN_RSP", 6: "ADV_SCAN_IND"}


def crc24(pdu: bytes) -> bytes:
    """LE advertising CRC, reflected to match the FIFO's bit/byte order."""
    state = 0xAAAAAA  # bit-reversed 0x555555
    for value in pdu:
        state ^= value
        for _ in range(8):
            state = (state >> 1) ^ (0xDA6000 if state & 1 else 0)
    return state.to_bytes(3, "little")


def local_name(ad: bytes) -> str:
    """Prefer Complete Local Name to Shortened Local Name in AD structures."""
    short = ""
    while ad:
        length = ad[0]
        if length == 0 or length >= len(ad):
            break
        if ad[1] in (8, 9):
            name = ad[2:1 + length].decode("utf-8", errors="replace")
            if ad[1] == 9:
                return name
            short = name
        ad = ad[1 + length:]
    return short


@dataclass(frozen=True, slots=True)
class Record:
    version: int
    kind: int
    channel: int
    length: int
    seq: int
    ticks: int
    drops: int
    data: bytes
    reserved: bytes

    @property
    def packet(self):
        return self.data[:self.length]

    @property
    def pdu_type(self):
        return self.data[0] & 0x0F

    def error(self):
        if self.version != 1 or self.channel not in CHANNELS or self.reserved != b"\x00\x00":
            return "format"
        if self.kind == STATUS:
            return "format" if self.length else None
        if self.kind == RX_BAD_CRC:
            return "crc"
        if self.kind != DATA or not 11 <= self.length <= 42:
            return "format"
        if self.data[1] + 5 != self.length or self.pdu_type not in ADV_TYPES:
            return "format"
        if self.pdu_type == 1 and self.data[1] != 12:
            return "format"
        if crc24(self.packet[:-3]) != self.packet[-3:]:
            return "crc"
        return None

    def describe(self):
        address = self.data[2:8][::-1].hex(":")
        # ADV_DIRECT_IND contains TargetA in place of AdvData.
        name = "" if self.pdu_type == 1 else local_name(self.packet[8:-3])
        return f"CH{self.channel} {address} {ADV_TYPES[self.pdu_type]} name={name!r}"

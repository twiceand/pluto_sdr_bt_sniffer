# SPDX-License-Identifier: Apache-2.0
"""The 64-byte ble-adv-rx record format and independent host checks."""

from dataclasses import dataclass
from struct import Struct


RECORD = Struct("<BBBBIQI42s2s")
DATA, STATUS, RX_BAD_CRC = 1, 2, 3
CHANNELS = (37, 38, 39)
ADV_TYPES = {0: "ADV_IND", 1: "ADV_DIRECT_IND", 2: "ADV_NONCONN_IND",
             4: "SCAN_RSP", 6: "ADV_SCAN_IND"}
SCAN_REQ, CONNECT_IND = 3, 5
REQUEST_LENGTHS = {SCAN_REQ: 12, CONNECT_IND: 34}


def crc24(pdu: bytes, init: int = 0x555555) -> bytes:
    """LE link CRC. CRCInit is the LE integer from the request, not air-order bytes."""
    state = 0xAAAAAA if init == 0x555555 else int(f"{init:024b}"[::-1], 2)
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
    # The normalized replay ABI has no native receiver metadata.
    hw_ticks: int | None = None
    phase: int | None = None
    epoch: int | None = None
    link_aa: int | None = None
    crc_init: int | None = None
    event: int | None = None
    phy: int = 1
    direction: int = 0

    @property
    def packet(self):
        return self.data[:self.length]

    @property
    def pdu_type(self):
        return self.data[0] & 0x0F if self.link_aa is None else None

    def error(self):
        if self.link_aa is not None:
            if not (0 <= self.channel <= 36 and self.crc_init is not None and
                    self.link_aa not in (0, 0x8e89bed6, 0xffffffff) and
                    5 <= self.length == len(self.data) <= 260 and
                    self.length == self.data[1] + 5 and self.data[0] & 3):
                return "format"
            if self.kind != DATA or crc24(self.data[:-3], self.crc_init) != self.data[-3:]:
                return "crc"
            return None
        if self.version != 1 or self.channel not in CHANNELS or self.reserved != b"\x00\x00":
            return "format"
        if self.kind == STATUS:
            return "format" if self.length else None
        if self.kind == RX_BAD_CRC:
            return "crc"
        if self.kind != DATA or not 11 <= self.length <= 42:
            return "format"
        if self.data[1] + 5 != self.length or self.pdu_type > 6:
            return "format"
        if self.pdu_type in REQUEST_LENGTHS and self.data[1] != REQUEST_LENGTHS[self.pdu_type]:
            return "format"
        if self.pdu_type == 1 and self.data[1] != 12:
            return "format"
        if crc24(self.packet[:-3]) != self.packet[-3:]:
            return "crc"
        return None

    def describe(self):
        if self.link_aa is not None:
            return (f"CH{self.channel} LE {self.phy}M AA=0x{self.link_aa:08x} "
                    f"event={self.event} LLID={self.data[0] & 3} length={self.data[1]}")
        address = self.data[2:8][::-1].hex(":")
        if self.pdu_type == CONNECT_IND:
            # The over-air AA of this packet is still the advertising AA.
            # LLData starts after Header + InitA + AdvA.
            advertiser = self.data[8:14][::-1].hex(":")
            aa = int.from_bytes(self.data[14:18], "little")
            crc_init = int.from_bytes(self.data[18:21], "little")
            interval = int.from_bytes(self.data[24:26], "little")
            return (f"CH{self.channel} CONNECT_IND {address} -> {advertiser} "
                    f"AA=0x{aa:08x} CRCInit=0x{crc_init:06x} interval={interval * 1.25:g}ms "
                    f"ChM={self.data[30:35].hex()} hop={self.data[35] & 31} "
                    f"ChSel={(self.data[0] >> 5) & 1}")
        if self.pdu_type == SCAN_REQ:
            return f"CH{self.channel} SCAN_REQ"
        # ADV_DIRECT_IND contains TargetA in place of AdvData.
        name = "" if self.pdu_type == 1 else local_name(self.packet[8:-3])
        return f"CH{self.channel} {address} {ADV_TYPES[self.pdu_type]} name={name!r}"

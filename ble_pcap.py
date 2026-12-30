# SPDX-License-Identifier: Apache-2.0
"""Nanosecond PCAP and PCAPNG with Wireshark's BLE link-layer RF pseudo-header."""

from contextlib import AbstractContextManager
import os
from pathlib import Path
from struct import pack


# LINKTYPE_BLUETOOTH_LE_LL_WITH_PHDR numbers channels by (MHz - 2402) / 2.
_RF_INDEX = {37: 0, 38: 12, 39: 39}
_ADV_AA = 0x8E89BED6
# LE 1M, dewhitened, reference AA valid, CRC checked and valid. No dBm data.
_FLAGS = 0x0001 | 0x0010 | 0x0400 | 0x0800
_HEADER = pack("<IHHIIII", 0xA1B23C4D, 2, 4, 0, 0, 65535, 256)


def _pad(value):
    return value + bytes(-len(value) % 4)


def _option(code, value):
    return pack("<HH", code, len(value)) + _pad(value)


def _block(kind, body):
    size = len(body) + 12
    return pack("<II", kind, size) + body + pack("<I", size)


def _ng_header(interface):
    section = _block(0x0A0D0D0A, pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
    options = _option(2, interface.encode("utf-8")) + _option(9, bytes([9])) + bytes(4)
    return section + _block(1, pack("<HHI", 256, 0, 65535) + options)


class PcapWriter(AbstractContextManager):
    """Create a new capture without overwriting an existing file."""

    def __init__(self, path: str | Path, *, fifo=False, interface=None):
        self.enhanced = interface is not None or Path(path).suffix.lower() == ".pcapng"
        self.previous = None
        if fifo:
            # Connect to an existing extcap pipe; never create or truncate it.
            fd = os.open(path, os.O_WRONLY | getattr(os, "O_BINARY", 0))
            self._file = os.fdopen(fd, "wb", buffering=0)
        else:
            self._file = open(path, "xb")
        try:
            self._file.write(_ng_header(interface or "pluto_ble") if self.enhanced else _HEADER)
            self._file.flush()
        except BaseException:
            self._file.close()
            raise

    def write(self, pdu_crc: bytes, channel: int, time_ns: int, *, metadata=None) -> None:
        """Record one CRC-verified, dewhitened PDU + air-order CRC at Unix time_ns."""
        data = metadata is not None and metadata.link_aa is not None
        flags = _FLAGS
        if data:
            if not 0 <= channel <= 36 or metadata.phy not in (1, 2) or metadata.direction not in (0, 1, 2):
                raise ValueError("invalid data-channel RF context")
            index = channel + (1 if channel < 11 else 2)
            aa = metadata.link_aa
            flags |= (metadata.phy - 1) << 14
            flags |= (0, 2, 3)[metadata.direction] << 7
        else:
            if channel not in _RF_INDEX:
                raise ValueError("expected a primary advertising channel (37, 38 or 39)")
            index, aa = _RF_INDEX[channel], _ADV_AA
        if len(pdu_crc) < 5 or len(pdu_crc) != 2 + pdu_crc[1] + 3:
            raise ValueError("PDU length does not match header and CRC")
        seconds, nanos = divmod(time_ns, 1_000_000_000)
        if not 0 <= seconds <= 0xFFFFFFFF:
            raise ValueError("timestamp outside the PCAP range")

        # Ten-byte pseudo-header, then the LL packet beginning at the access address.
        rf = pack("<B3xIH", index, aa, flags)
        packet = rf + pack("<I", aa) + pdu_crc
        if not self.enhanced:
            self._file.write(pack("<IIII", seconds, nanos, len(packet), len(packet)) + packet)
            return

        # Keep the complete RF + LL bytes standard. A versioned EPB comment
        # carries Pluto metadata without pretending this is a Nordic device.
        air_us = (6 + len(pdu_crc)) * 4 if data and metadata.phy == 2 else (5 + len(pdu_crc)) * 8
        note = f"PlutoSDR BLE v1 ch={channel} mhz={2402 + 2*index} air_us={air_us}"
        if data:
            note += f" event={metadata.event} dir={metadata.direction}"
        if metadata is not None and metadata.hw_ticks is not None:
            note += (f" seq={metadata.seq} tick={metadata.hw_ticks} phase={metadata.phase}"
                     f" epoch={metadata.epoch} drops={metadata.drops}")
        if self.previous is not None:
            last_time, last_air = self.previous
            delta = time_ns - last_time
            note += f" delta_ns={delta} gap_ns={delta - last_air * 1000}"
        fixed = pack("<IIIII", 0, time_ns >> 32, time_ns & 0xffffffff, len(packet), len(packet))
        body = fixed + _pad(packet) + _option(1, note.encode("ascii")) + bytes(4)
        self._file.write(_block(6, body))
        self.previous = time_ns, air_us

    def flush(self) -> None:
        self._file.flush()

    def close(self) -> None:
        self._file.close()

    def __exit__(self, *exc):
        self.close()

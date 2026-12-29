# SPDX-License-Identifier: Apache-2.0
"""Classic nanosecond PCAP with Wireshark's BLE link-layer RF pseudo-header."""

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


class PcapWriter(AbstractContextManager):
    """Create a new capture without overwriting an existing file."""

    def __init__(self, path: str | Path, *, fifo=False):
        if fifo:
            # Connect to an existing extcap pipe; never create or truncate it.
            fd = os.open(path, os.O_WRONLY | getattr(os, "O_BINARY", 0))
            self._file = os.fdopen(fd, "wb", buffering=0)
        else:
            self._file = open(path, "xb")
        try:
            self._file.write(_HEADER)
            self._file.flush()
        except BaseException:
            self._file.close()
            raise

    def write(self, pdu_crc: bytes, channel: int, time_ns: int) -> None:
        """Record one CRC-verified, dewhitened PDU + air-order CRC at Unix time_ns."""
        if channel not in _RF_INDEX:
            raise ValueError("expected a primary advertising channel (37, 38 or 39)")
        if len(pdu_crc) < 5 or len(pdu_crc) != 2 + pdu_crc[1] + 3:
            raise ValueError("PDU length does not match header and CRC")
        seconds, nanos = divmod(time_ns, 1_000_000_000)
        if not 0 <= seconds <= 0xFFFFFFFF:
            raise ValueError("timestamp outside the PCAP range")

        # Ten-byte pseudo-header, then the LL packet beginning at the access address.
        rf = pack("<B3xIH", _RF_INDEX[channel], _ADV_AA, _FLAGS)
        packet = rf + pack("<I", _ADV_AA) + pdu_crc
        record = pack("<IIII", seconds, nanos, len(packet), len(packet))
        self._file.write(record + packet)

    def flush(self) -> None:
        self._file.flush()

    def close(self) -> None:
        self._file.close()

    def __exit__(self, *exc):
        self.close()

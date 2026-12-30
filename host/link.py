# SPDX-License-Identifier: Apache-2.0
"""Reassemble PL link slots. Never infer a missing access address or missing bytes."""
from .records import CONNECT_IND, DATA, RX_BAD_CRC, Record
from .pluto import SLOT, normalize

SENSOR = bytes.fromhex("26 32 d4 41 95 fb")
ADVERTISER = "fb:95:41:d4:32:26 random"


class LinkDecoder:
    def __init__(self, channels):
        self.channels = channels
        self.expected = None
        self.last_tick = 0
        self.authority = None
        self.partial = bytearray()
        self.header = None

    def feed(self, raw, drops=0):
        seq, ch, flags, size, phase, tick, epoch, data = SLOT.unpack(raw)
        if not size:
            if ch not in self.channels or flags:
                raise ValueError("bad link heartbeat")
            return None
        if self.expected is not None and seq != self.expected:
            raise RuntimeError("link slot discontinuity; recapture from CONNECT_IND")
        self.expected = (seq + 1) & 0xffffffff
        if tick < self.last_tick:
            raise RuntimeError("link timestamp moved backwards")
        self.last_tick = tick
        if not flags & 0x80:
            if self.partial or ch not in self.channels:
                raise ValueError("unexpected advertising slot")
            r = normalize(raw, ch, drops, metadata=True)
            self.authority = None
            if (r.error() is None and r.pdu_type == CONNECT_IND and
                    r.data[0] & 0x80 and r.data[8:14] == SENSOR):
                self.authority = (int.from_bytes(r.data[14:18], "little"),
                                  int.from_bytes(r.data[18:21], "little"))
            return r

        if self.authority is None:
            raise ValueError("no verified lab CONNECT_IND for data")
        aa, crc_init = self.authority
        fragment = phase >> 3
        direction = (flags >> 4) & 3
        more = bool(flags & 8)
        phy = 2 if flags & 64 else 1
        if (ch > 36 or size > 42 or (more and size != 42) or
                direction == 3 or (flags & 7) not in (1, 3) or
                fragment != len(self.partial) // 42 or fragment > 6):
            raise ValueError("invalid link fragment")
        header = (ch, flags & ~8, phase & 7, tick, epoch)
        if not fragment:
            self.header = header
        if self.header != header:
            raise ValueError("link metadata changed during assembly")
        self.partial.extend(data[:size])
        if len(self.partial) > 260 or (more and len(self.partial) >= 260):
            raise ValueError("oversized LL PDU")
        if more:
            return None
        packet = bytes(self.partial)
        self.partial.clear()
        r = Record(1, DATA if flags & 2 else RX_BAD_CRC, ch, len(packet),
                   (seq - fragment) & 0xffffffff, (tick * 25 + 2) // 4,
                   drops, packet, bytes(2), hw_ticks=tick, phase=phase & 7,
                   epoch=epoch >> 16, link_aa=aa, crc_init=crc_init, phy=phy,
                   event=epoch & 65535, direction=direction)
        if (r.error() is None and packet[0] & 3 == 3 and packet[1]
                and packet[2] in (2, 3, 4, 5, 6)):
            self.authority = None
        return r

    def finish(self):
        if self.partial:
            raise ValueError("incomplete LL PDU at end of stream")

# SPDX-License-Identifier: Apache-2.0
"""Decode one firmware/pluto/btle_proto.c schema-v1 NDJSON session."""

import json
import time

from .records import DATA, Record


_MASK64 = (1 << 64) - 1


def _uint64(value):
    return type(value) is int and 0 <= value <= _MASK64


def _packet(event, tick):
    # pdu_hex contains the received CRC. Never synthesize one from payload_hex.
    raw = event.get("pdu_hex")
    try:
        packet = bytes.fromhex(raw) if isinstance(raw, str) and len(raw) <= 84 else b""
    except ValueError:
        packet = b""
    channel = event.get("ch")
    if type(channel) is not int:
        channel = -1
    rec = Record(1, DATA, channel, len(packet), 0, tick, 0, packet, b"\0\0")
    if (event.get("kind") != "adv" or str(event.get("aa")).lower() != "8e89bed6"
            or len(packet) < 2
            or event.get("pdu_type", rec.pdu_type) != rec.pdu_type
            or event.get("plen", packet[1]) != packet[1]):
        return rec, "format"
    if event.get("crc_ok") is not True or event.get("crc_checked", True) is not True:
        return rec, "crc"
    return rec, rec.error()


def ndjson_records(lines, start_ns, streaming):
    """Yield (packet, Unix ns, error), retaining the hardware counter's precision."""
    anchor = None
    stopped = False
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError as exc:
            raise ValueError(f"NDJSON line {number}: {exc}") from exc
        if not isinstance(event, dict) or event.get("v") != 1:
            raise ValueError(f"NDJSON line {number}: expected schema v1")
        if event.get("t") == "status":
            if event.get("event") == "start":
                if anchor is not None:
                    raise ValueError("expected only one Pluto session per capture")
                anchor = event.get("anchor_ticks")
                hz = event.get("tick_hz")
                if (event.get("board", "pluto") != "pluto" or not _uint64(anchor)
                        or not _uint64(hz) or hz == 0):
                    raise ValueError("expected Pluto start with anchor_ticks and positive tick_hz")
                if start_ns is None:
                    start_ns = time.time_ns() if streaming else 0
            elif event.get("event") == "error":
                raise RuntimeError(f"Pluto error: {event.get('msg')!r}")
            elif event.get("event") == "stop":
                stopped = True
            continue
        if event.get("t") != "pkt":
            continue
        if anchor is None or stopped:
            raise ValueError(f"NDJSON line {number}: packet outside Pluto start/stop session")
        tick = event.get("hw_ticks")
        if not _uint64(tick):
            raise ValueError(f"NDJSON line {number}: invalid hw_ticks")
        delta = (tick - anchor) & _MASK64
        stamp = start_ns + delta * 1_000_000_000 // hz
        record, error = _packet(event, tick)
        yield record, stamp, error
    if anchor is None:
        raise ValueError("missing Pluto start event")

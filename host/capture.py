# SPDX-License-Identifier: Apache-2.0
"""Receive primary BLE advertisements from PlutoSDR or replay FPGA records."""

import argparse
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
import sys
import time

from ble_pcap import PcapWriter
from .ndjson import ndjson_records
from .records import CHANNELS, CONNECT_IND, RECORD, SCAN_REQ, STATUS, Record


TICK_NS = 10  # Normalized host time base. Native Pluto ticks use 16 MHz.


@dataclass
class Stats:
    packets: int = 0
    status: int = 0
    bad_crc: int = 0
    invalid: int = 0
    drops: int = 0
    gaps: int = 0
    reordered: int = 0
    filtered_requests: int = 0
    connect_ind: int = 0
    expected: int | None = 0

    def accept(self, record, error, binary):
        if error == "format":
            self.invalid += 1
            return False
        self.drops = record.drops
        if record.kind == STATUS:
            self.status += 1
            return False

        # Only binary records have per-channel sequences. The NDJSON sequence
        # is global, so tracking it per channel would manufacture false gaps.
        if binary:
            if self.expected is None:
                self.expected = record.seq
            distance = (record.seq - self.expected) & 0xFFFFFFFF
            if distance < 0x80000000:
                self.gaps += distance
                self.expected = (record.seq + 1) & 0xFFFFFFFF
            else:
                self.reordered += 1
        if error == "crc":
            self.bad_crc += 1
            return False
        # Consume both request types in sequence order, but retain CONNECT_IND
        # so Wireshark can establish the link context from its original bytes.
        if record.pdu_type == SCAN_REQ:
            self.filtered_requests += 1
            return False
        return True


def replay(path):
    data = path.read_bytes()
    if len(data) % RECORD.size:
        raise ValueError(f"{path}: truncated input, expected whole {RECORD.size}-byte records")
    return (data[i:i + RECORD.size] for i in range(0, len(data), RECORD.size))


def binary_records(source, start_ns, live):
    origin_ns = start_ns if live or start_ns is not None else 0
    for chunk in source:
        if isinstance(chunk, Record):
            record = chunk
        else:
            if len(chunk) != RECORD.size:
                raise ValueError(f"expected a {RECORD.size}-byte record, got {len(chunk)} bytes")
            record = Record(*RECORD.unpack(chunk))
        elapsed = (record.hw_ticks * 125 // 2 if record.hw_ticks is not None
                   else record.ticks * TICK_NS)
        error = record.error()
        if record.phy == 2:
            # AA detection is 24 us from a 2M preamble start vs 40 us at 1M.
            elapsed += 16_000
        if origin_ns is None and not error and record.kind != STATUS:
            origin_ns = time.time_ns() - elapsed
        yield record, (origin_ns or 0) + elapsed, error


def capture(records, writer, *, live, quiet, stats, binary, device_filter=None):
    pending = []
    unknown = 0

    def emit(record, stamp):
        writer.write(record.packet, record.channel, stamp, metadata=record)
        stats[record.channel].packets += 1
        if record.pdu_type == CONNECT_IND:
            stats[record.channel].connect_ind += 1
        if live:
            writer.flush()
        if not quiet:
            seconds, nanos = divmod(stamp, 1_000_000_000)
            print(f"{seconds}.{nanos:09d} {record.describe()}", flush=live)

    for record, stamp, error in records:
        if record.channel not in stats:
            unknown += 1
            continue
        if not stats[record.channel].accept(record, error, binary):
            continue
        if device_filter is not None and not device_filter(record):
            continue
        if live:
            emit(record, stamp)
        else:
            pending.append((record, stamp))

    pending.sort(key=lambda pair: pair[1])
    for record, stamp in pending:
        emit(record, stamp)
    return unknown


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    select = parser.add_mutually_exclusive_group(required=True)
    select.add_argument("--replay", type=Path, metavar="FILE", help="64-byte FPGA records")
    select.add_argument("--ndjson", metavar="FILE", help="Pluto v1 NDJSON session, '-' for stdin")
    select.add_argument("--live", action="store_true", help="read the Pluto receiver")
    parser.add_argument("--duration-s", type=float, help="stop live RX after this many seconds (at block end)")
    parser.add_argument("--channel", choices=["37", "38", "39", "auto", "follow"], help="live channel (default 37)")
    parser.add_argument("--scan-mask", type=int, choices=range(1, 8), help="auto: bits 0..2 = CH37..39")
    parser.add_argument("--dwell-ms", type=int, help="auto: 1..1000 ms per channel, default 10")
    parser.add_argument("--uri", help="live IIO device URI")
    parser.add_argument("-o", "--output", type=Path, required=True, help="new PCAP file")
    parser.add_argument("--start-ns", type=int, help="Unix ns at binary tick 0 or NDJSON start"
                        " (default 0 for files, host clock for live/stdin)")
    parser.add_argument("--quiet", action="store_true", help="print summary only")
    args = parser.parse_args(argv)
    if not args.live and (args.uri is not None or args.channel is not None):
        parser.error("--uri and --channel require --live")
    auto = args.channel in ("auto", "follow")
    if (args.scan_mask is not None or args.dwell_ms is not None) and not auto:
        parser.error("--scan-mask and --dwell-ms require --live --channel auto or follow")
    if args.dwell_ms is not None and not 1 <= args.dwell_ms <= 1000:
        parser.error("--dwell-ms must be in 1..1000")
    if args.duration_s is not None and (not args.live or not 0 < args.duration_s <= 3600):
        parser.error("--duration-s requires --live and a positive value up to 3600")
    if args.start_ns is not None and not 0 <= args.start_ns < (1 << 32) * 1_000_000_000:
        parser.error("--start-ns is outside the PCAP timestamp range")

    # The FPGA sequence is free-running across capture sessions.
    stats = {ch: Stats(expected=None if args.live else 0)
             for ch in (range(40) if args.channel == "follow" else CHANNELS)}
    unknown = 0
    streaming = args.live or args.ndjson == "-"
    binary = args.ndjson is None
    try:
        if args.output.exists():
            raise FileExistsError(f"{args.output} already exists, choose another output path")
        if args.live:
            # Replaying records needs only the Python standard library.
            from .pluto import pluto_records
            options = {"metadata": True} if args.output.suffix.lower() == ".pcapng" else {}
            if auto:
                source = pluto_records(args.uri, args.channel, duration_s=args.duration_s,
                                       scan_mask=args.scan_mask or 7, dwell_ms=args.dwell_ms or 10, **options)
            else:
                source = pluto_records(args.uri, int(args.channel or 37), duration_s=args.duration_s, **options)
        elif args.ndjson is not None:
            source = (nullcontext(sys.stdin) if streaming
                      else open(args.ndjson, encoding="utf-8-sig"))
        else:
            source = nullcontext(replay(args.replay))
        with source as stream, PcapWriter(args.output) as writer:
            decoder = binary_records if binary else ndjson_records
            records = decoder(stream, args.start_ns, streaming)
            unknown = capture(records, writer, live=streaming, quiet=args.quiet,
                              stats=stats, binary=binary and not auto)
    except KeyboardInterrupt:
        print("Capture stopped.", file=sys.stderr)
    except (OSError, RuntimeError, ImportError, ValueError) as exc:
        print(f"Capture failed: {exc}", file=sys.stderr)
        return 1

    for channel, s in stats.items():
        if channel < 37 and not (s.packets or s.invalid or s.bad_crc):
            continue
        details = f" drops={s.drops} gaps={s.gaps} reordered={s.reordered}" if binary and not auto else ""
        print(f"CH{channel} packets={s.packets} status={s.status} bad_crc={s.bad_crc}"
              f" invalid={s.invalid}{details} filtered_requests={s.filtered_requests} connect_ind={s.connect_ind}")
    if unknown:
        print(f"invalid_channel={unknown}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

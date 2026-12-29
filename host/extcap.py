# SPDX-License-Identifier: Apache-2.0
"""Wireshark extcap for the Pluto BLE packet receiver."""

import argparse
import sys

from ble_pcap import PcapWriter
from .capture import Stats, binary_records, capture
from .records import CHANNELS

INTERFACE = "pluto_ble"


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--extcap-version", nargs="?")
    parser.add_argument("--extcap-interface", choices=[INTERFACE])
    parser.add_argument("--fifo")
    parser.add_argument("--channel", type=int, choices=CHANNELS, default=37)
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in ("extcap-interfaces", "extcap-dlts", "extcap-config", "capture"):
        mode.add_argument("--" + name, action="store_true")
    args = parser.parse_args(argv)

    if args.extcap_interfaces:
        print("extcap {version=1.0}{display=PlutoSDR BLE Sniffer}")
        print(f"interface {{value={INTERFACE}}}{{display=PlutoSDR BLE Sniffer}}")
    elif not args.extcap_interface:
        parser.error("missing --extcap-interface")
    elif args.extcap_dlts:
        print("dlt {number=256}{name=BLUETOOTH_LE_LL_WITH_PHDR}{display=BLE LL with RF header}")
    elif args.extcap_config:
        print("arg {number=0}{call=--channel}{display=Advertising channel}{type=selector}")
        for ch, mhz in ((37, 2402), (38, 2426), (39, 2480)):
            default = "{default=true}" if ch == 37 else ""
            print(f"value {{arg=0}}{{value={ch}}}{{display=CH{ch} ({mhz} MHz)}}{default}")
    else:
        if not args.fifo:
            parser.error("missing --fifo")
        from .pluto import pluto_records
        try:
            with PcapWriter(args.fifo, fifo=True) as writer, pluto_records(None, args.channel) as stream:
                records = binary_records(stream, None, True)
                capture(records, writer, live=True, quiet=True, binary=True,
                        stats={args.channel: Stats(expected=None)})
        except (BrokenPipeError, KeyboardInterrupt):
            return 0
        except (OSError, RuntimeError, ImportError, ValueError) as exc:
            print(f"PlutoSDR BLE Sniffer: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

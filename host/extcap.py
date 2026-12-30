# SPDX-License-Identifier: Apache-2.0
"""Wireshark extcap for the Pluto BLE packet receiver."""

import argparse
import sys

from ble_pcap import PcapWriter
from .capture import Stats, binary_records, capture
from .records import CHANNELS
from .toolbar import advertise_controls, toolbar
from .pluto import pluto_records, scan_modes

INTERFACE = "pluto_ble"
AUTO = "pluto_ble_scan"
FOLLOW = "pluto_ble_hr"
MASKS = {7: "37 + 38 + 39", 3: "37 + 38", 5: "37 + 39", 6: "38 + 39"}


def auto_config():
    print("arg {number=0}{call=--scan-mask}{display=Advertising channels}{type=selector}")
    for mask, label in MASKS.items():
        default = "{default=true}" if mask == 7 else ""
        print(f"value {{arg=0}}{{value={mask}}}{{display={label}}}{default}")
    print("arg {number=1}{call=--dwell-ms}{display=Dwell per channel (ms)}"
          "{type=integer}{range=1,1000}{default=10}")


def main(argv=None):
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--extcap-version", nargs="?")
    parser.add_argument("--extcap-interface", choices=[INTERFACE, AUTO, FOLLOW])
    parser.add_argument("--fifo")
    parser.add_argument("--extcap-control-in")
    parser.add_argument("--extcap-control-out")
    parser.add_argument("--channel", type=int, choices=CHANNELS)
    parser.add_argument("--scan-mask", type=int, choices=MASKS)
    parser.add_argument("--dwell-ms", type=int)
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in ("extcap-interfaces", "extcap-dlts", "extcap-config", "capture"):
        mode.add_argument("--" + name, action="store_true")
    args = parser.parse_args(argv)

    follow = args.extcap_interface == FOLLOW
    auto = args.extcap_interface in (AUTO, FOLLOW)
    if auto and args.channel is not None:
        parser.error("use --scan-mask on Auto Scan")
    if not auto and (args.scan_mask is not None or args.dwell_ms is not None):
        parser.error("scan options require pluto_ble_scan")
    if args.dwell_ms is not None and not 1 <= args.dwell_ms <= 1000:
        parser.error("--dwell-ms must be 1..1000")

    if args.extcap_interfaces:
        print("extcap {version=1.0}{display=PlutoSDR BLE Sniffer}{control=1}")
        print(f"interface {{value={INTERFACE}}}{{display=PlutoSDR BLE Sniffer}}")
        scan, link = scan_modes()
        if scan:
            print(f"interface {{value={AUTO}}}{{display=PlutoSDR BLE Auto Scan (advertising only)}}")
            if link:
                print(f"interface {{value={FOLLOW}}}{{display=PlutoSDR BLE HR Follow}}")
        advertise_controls()
    elif not args.extcap_interface:
        parser.error("missing --extcap-interface")
    elif args.extcap_dlts:
        print("dlt {number=256}{name=BLUETOOTH_LE_LL_WITH_PHDR}{display=BLE LL with RF header}")
    elif args.extcap_config and auto:
        auto_config()
    elif args.extcap_config:
        print("arg {number=0}{call=--channel}{display=Advertising channel}{type=selector}")
        for ch, mhz in ((37, 2402), (38, 2426), (39, 2480)):
            default = "{default=true}" if ch == 37 else ""
            print(f"value {{arg=0}}{{value={ch}}}{{display=CH{ch} ({mhz} MHz)}}{default}")
    else:
        if not args.fifo:
            parser.error("missing --fifo")
        if auto:
            source = pluto_records(None, "follow" if follow else "auto", scan_mask=args.scan_mask or 7,
                                  dwell_ms=args.dwell_ms or 10, metadata=True)
        else:
            source = pluto_records(None, args.channel or 37, metadata=True)
        try:
            with (PcapWriter(args.fifo, fifo=True, interface=args.extcap_interface) as writer,
                  toolbar(args.extcap_control_in, args.extcap_control_out) as device_filter,
                  source as stream):
                records = binary_records(stream, None, True)
                capture(records, writer, live=True, quiet=True, binary=not auto,
                        stats={ch: Stats(expected=None) for ch in (range(40) if follow else CHANNELS)},
                        device_filter=device_filter)
        except (BrokenPipeError, KeyboardInterrupt):
            return 0
        except (OSError, RuntimeError, ImportError, ValueError) as exc:
            print(f"PlutoSDR BLE Sniffer: {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

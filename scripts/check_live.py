# SPDX-License-Identifier: Apache-2.0
"""One finite RX pass per advertising channel, with local TShark verification."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ble_pcap import PcapWriter
from doctor import choose_usb
from host.capture import Stats, binary_records, capture
from host.pluto import pluto_records

RF = {37: "0", 38: "12", 39: "39"}
COUNTERS = ("iq_count", "rx_good", "rx_bad", "fault", "io_errors",
            "iq_overflows", "host_drops", "queue_drops")


def tool(name):
    found = shutil.which(name)
    if not found:
        found = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Wireshark" / (name + ".exe")
        if not found.is_file():
            raise RuntimeError(f"Missing {name}. Install the Wireshark command line tools.")
    return found


def inspect(path, expected):
    lines = subprocess.check_output([tool("tshark"), "-r", path, "-T", "fields",
                                     "-e", "btle_rf.channel", "-e", "btle.crc"],
                                    text=True).splitlines()
    if len(lines) != len(expected) or any(not line.startswith(ch + "\t") or not line.split("\t")[1]
                                          for line, ch in zip(lines, expected)):
        raise RuntimeError(f"Unexpected TShark channel, count or missing CRC in {path}")


def check(iio, uri, directory, seconds):
    paths = []
    results = {}
    expected = []
    for ch, rf in RF.items():
        path = directory / f"ch{ch}.pcap"
        paths.append(path)
        stats = Stats(expected=None)
        with pluto_records(uri, ch, duration_s=seconds) as stream, PcapWriter(path) as writer:
            unknown = capture(binary_records(stream, None, True), writer, live=True, quiet=True,
                              stats={ch: stats}, binary=True)
        # Read the driver's final snapshot, after it has stopped polling.
        ctx = iio.Context(uri)
        dev = ctx.find_device("ble-adv-rx")
        hw = {k: int(dev.attrs[k].value) for k in COUNTERS}
        del dev, ctx
        host = {k: v for k, v in vars(stats).items() if k != "expected"}
        host["unknown_channel"] = unknown
        # The FPGA runs until the driver closes. A clean sequence alone
        # cannot exclude extra frames in flight after the last USB block.
        delta = hw["rx_good"] - stats.packets - stats.filtered_requests
        print(f"CH{ch}", host, hw, f"good_delta={delta}", flush=True)
        results[ch] = dict(host=host, fpga=hw, good_delta=delta)
        (directory / "results.json").write_text(
            json.dumps(dict(mode="sequential", requested_seconds=seconds, channels=results),
                       indent=2) + "\n", encoding="utf8")
        if not stats.packets or not hw["iq_count"]:
            raise RuntimeError(f"CH{ch}: no verified advertising packets or IQ samples")
        if (unknown or stats.invalid or stats.drops or stats.gaps or stats.reordered or
                any(hw[k] for k in ("fault", "io_errors", "iq_overflows", "host_drops", "queue_drops"))):
            raise RuntimeError(f"CH{ch}: receiver or continuity error, see results.json")
        inspect(path, [rf] * stats.packets)
        expected.extend([rf] * stats.packets)
    merged = directory / "nano-ble.pcap"
    subprocess.run([tool("mergecap"), "-F", "nsecpcap", "-w", merged, *paths], check=True)
    inspect(merged, expected)
    print(f"PASS sequential RX and PCAP decode: {len(expected)} packets, {merged}")
    if any(row["good_delta"] for row in results.values()):
        print("FPGA and host valid counts differ. See good_delta in results.json.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri")
    parser.add_argument("--seconds", type=float, default=5, help="seconds per channel (0.1 to 60)")
    args = parser.parse_args()
    if not 0.1 <= args.seconds <= 60:
        parser.error("expected 0.1 to 60 seconds per channel")
    tool("mergecap")
    tool("tshark")
    import iio  # run after activate.ps1 sets PATH to the local libiio DLL

    uri = args.uri or choose_usb(iio.scan_contexts())
    directory = ROOT / "build" / datetime.now().strftime("nano-air-%Y%m%d-%H%M%S")
    directory.mkdir(parents=True)
    print(directory, flush=True)
    check(iio, uri, directory, args.seconds)


if __name__ == "__main__":
    main()

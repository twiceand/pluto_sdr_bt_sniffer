# SPDX-License-Identifier: Apache-2.0
"""Check live HR Follow evidence, or inspect a supplied capture without claiming RF."""
import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import time

from check_live import ROOT, tool
from check_scan_stream import state
from host.link import ADVERTISER
from host.pluto import scan_available

FIELDS = ("frame.number", "frame.time_epoch", "btle.advertising_address",
          "btle.link_layer_data.access_address", "btle.access_address",
          "btle.data_header.llid", "btle.control_opcode", "btl2cap.cid",
          "btatt.opcode", "btle_rf.channel", "btle_rf.phy",
          "btle_rf.flags.crc_valid", "_ws.malformed")


def inspect(path):
    args = [tool("tshark"), "-n", "-r", path, "-Y", "btle", "-T", "fields", "-E", "occurrence=f"]
    for field in FIELDS:
        args += ["-e", field]
    output = subprocess.check_output(args, text=True, encoding="utf8", timeout=60)
    sessions = []
    session = None
    last = Decimal(0)
    for line in output.splitlines():
        frame, stamp, address, aa, observed, llid, op, cid, att, rf, phy, crc, malformed = line.split("\t")
        if Decimal(stamp) < last:
            raise ValueError("timestamps moved backwards")
        last = Decimal(stamp)
        if aa and address.lower() == ADVERTISER.split()[0] and crc.lower() in ("1", "true"):
            session = dict(request=int(frame), aa=aa, ll=0, channels=Counter(), phy=Counter(),
                           control=Counter(), l2cap=Counter(), att=Counter(), malformed=0)
            sessions.append(session)
            continue
        if not llid:
            session = None
            continue
        if session is None or observed != session["aa"] or crc.lower() not in ("1", "true"):
            raise ValueError(f"orphan or unverified data at frame {frame}")
        index = int(rf)
        if index not in range(1, 39) or index == 12:
            raise ValueError(f"bad RF channel at frame {frame}")
        ch = index - (1 if index < 12 else 2)
        session["ll"] += 1
        session["channels"][ch] += 1
        session["phy"][phy] += 1
        if malformed:
            session["malformed"] += 1
        else:
            for field, value in (("control", op), ("l2cap", cid), ("att", att)):
                if value:
                    session[field][value] += 1
        if op in ("0x02", "0x03", "0x04", "0x05", "0x06"):
            session = None
    return sessions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read", type=Path)
    parser.add_argument("--seconds", type=int, default=60)
    args = parser.parse_args()
    if args.read:
        path = args.read
    else:
        if not 5 <= args.seconds <= 3600:
            parser.error("seconds must be 5..3600")
        if not scan_available(follow=True):
            parser.error("HR Follow hardware unavailable")
        before = state()
        if before["armed"] or before["fastlock"] or not before["tx_off"]:
            raise RuntimeError("Radio busy")
        path = ROOT / "build" / f"hr-link-{time.time_ns()}.pcapng"
        print("Start an unencrypted lab sensor connection after capture starts.", flush=True)
        subprocess.run([tool("tshark"), "-i", "pluto_ble_hr", "-a", f"duration:{args.seconds}",
                        "-w", path], check=True, timeout=args.seconds+45)
        deadline = time.monotonic()+12
        after = state()
        while after["armed"] and time.monotonic() < deadline:
            time.sleep(.2)
            after = state()
        print("Radio after stop:", after)
        if (after["armed"] or after["fastlock"] or not after["tx_off"] or
                abs(after["lo"] - before["lo"]) > 10 or
                any(after["counts"][k] for k in ("queue_drops","host_drops","fault","iq_overflows","io_errors"))):
            raise RuntimeError("Radio recovery or receive counters failed")
    sessions = inspect(path)
    print(json.dumps(sessions, indent=2))
    if not any(s["control"] and s["att"] and s["l2cap"]["0x0004"] and
               len(s["channels"]) >= 2 and not s["malformed"] for s in sessions):
        raise RuntimeError(f"Missing complete CONNECT_IND ? LL ? L2CAP ? ATT evidence in {path}")
    print("FILE_LAYERS_PASS" if args.read else "LIVE_HR_FOLLOW_PASS", path)


if __name__ == "__main__":
    main()

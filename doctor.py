# SPDX-License-Identifier: Apache-2.0
"""Check the host, enumerate PlutoSDR over IIO, and optionally test RX only."""

import argparse
from ctypes.util import find_library
from importlib.metadata import version
import os
from pathlib import Path
import sys


def host():
    if sys.platform == "win32":
        native = Path(sys.prefix) / "iio" / "Windows-VS-2019-x64"
        if native.is_dir():
            os.environ["PATH"] = str(native) + os.pathsep + os.environ["PATH"]
        print("libiio.dll", find_library("libiio.dll") or "not found")

    import adi
    import iio
    import numpy as np
    from scipy import signal
    import serial

    print("Python", sys.version.split()[0], sys.executable)
    print(" ".join(f"{pkg}={version(pkg)}" for pkg in
                   ("numpy", "scipy", "pyadi-iio", "pylibiio", "pyserial")))
    print("libiio", iio.version)
    if iio.version[:2] != (0, 26):
        raise RuntimeError("Expected the project libiio 0.26. Run setup.ps1.")
    if not hasattr(adi, "Pluto") or not hasattr(serial, "Serial"):
        raise RuntimeError("Missing Pluto or serial bindings.")
    if not np.allclose(signal.lfilter([1, -1], [1], [1., 3.]), [1., 2.]):
        raise RuntimeError("DSP smoke test failed.")
    print("HOST OK")
    return iio


def choose_usb(contexts):
    matches = [uri for uri, name in contexts.items()
               if uri.startswith("usb:") and ("pluto" in name.lower() or "0456:b673" in name.lower())]
    if not matches:
        raise RuntimeError("No USB PlutoSDR detected. Check the USB data cable and IIO driver, or specify --uri.")
    if len(matches) > 1:
        raise RuntimeError("Multiple PlutoSDRs. Select one with --uri " + " or --uri ".join(matches))
    return matches[0]


def check_devices(iio, uri, *, ble=False):
    ctx = iio.Context(uri)
    print("IIO OK", uri, ctx.attrs.get("hw_model", "?"), ctx.attrs.get("fw_version", "?"))
    names = [d.name for d in ctx.devices]
    print("Devices:", ", ".join(name or "?" for name in names) or "(none)")
    # adi.Pluto initializes both RX and TX device handles, even for receive-only work.
    required = (("ad9361-phy", "ble-adv-rx") if ble else
                ("ad9361-phy", "cf-ad9361-lpc", "cf-ad9361-dds-core-lpc"))
    missing = [name for name in required if name not in names]
    if missing:
        print("RX BLOCKED: missing", ", ".join(missing))
        print("Check the device boot log and firmware/device tree. Serial COM is not an IQ source.")
        return False
    if ble:
        dev = ctx.find_device("ble-adv-rx")
        scan = dev.find_channel("count0", False)
        if scan is None or "channel" not in dev.attrs:
            print("BLE BLOCKED: wrong scan channel or missing channel selector")
            return False
        scan.enabled = True
        try:
            if dev.sample_size != 64:
                print(f"BLE BLOCKED: expected 64-byte scan, found {dev.sample_size}")
                return False
        finally:
            scan.enabled = False
        print("BLE IIO interface present. Buffer not opened. FPGA and RF untested.")
    else:
        print("Pluto IIO nodes present.")
    return True


def sample(uri):
    import adi
    import numpy as np

    with adi.Pluto(uri=uri) as pluto:
        pluto.rx_buffer_size = 16384
        try:
            iq = np.asarray(pluto.rx())
            if iq.shape != (16384,) or not np.iscomplexobj(iq) or not np.isfinite(iq).all():
                raise RuntimeError("Unexpected IQ format or length")
            if not np.any(iq != iq[0]):
                raise RuntimeError("Constant IQ buffer. Check the sample path.")
            print(f"RX OK: {iq.size} IQ samples, rate={pluto.sample_rate} LO={pluto.rx_lo} Hz")
        finally:
            pluto.rx_destroy_buffer()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="test the local software only")
    parser.add_argument("--uri", help="explicit IIO URI, otherwise discover one USB Pluto")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rx", action="store_true", help="read one RX buffer at current settings")
    mode.add_argument("--ble", action="store_true", help="check the packet IIO device without starting RX")
    args = parser.parse_args()
    if args.offline and (args.rx or args.uri or args.ble):
        parser.error("--offline cannot be used with --rx, --ble or --uri")
    try:
        iio = host()
    except Exception as exc:
        print(f"HOST ERROR: {exc}. Run setup.ps1.", file=sys.stderr)
        return 1
    if args.offline:
        return 0
    try:
        uri = args.uri or choose_usb(iio.scan_contexts())
        if not check_devices(iio, uri, ble=args.ble):
            return 3
    except Exception as exc:
        print(f"IIO ERROR: {exc}", file=sys.stderr)
        return 2
    if args.rx:
        try:
            sample(uri)
        except Exception as exc:
            print(f"RX ERROR: {exc}", file=sys.stderr)
            return 4
    return 0


if __name__ == "__main__":
    sys.exit(main())

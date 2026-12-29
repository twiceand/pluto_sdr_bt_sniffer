# SPDX-License-Identifier: Apache-2.0
"""Check PS/PL SPI agreement, RX BIST tone and live ADC DMA. No TX."""
import argparse
from datetime import datetime
import json
import traceback
from pathlib import Path

import numpy as np
from doctor import choose_usb, host
from .pluto import tune

COUNT = 16384
FS = 8_000_000
TONE = 0x1B  # RX injection, tone enabled, -6 dB, Fs/32


def check(ok, why):
    if not ok:
        raise RuntimeError(why)


def probe(dev, command):
    reg = dev.attrs["rx_probe"]
    before = int(reg.value)
    reg.value = str(command)
    value = int(reg.value)
    check(value >> 24 == 0x53 and not value & 0x300, "FPGA SPI transfer failed")
    if before:
        check(((value >> 16) - (before >> 16)) % 256 == 1, "stale SPI response")
    return value & 0xff


def readback(dev, phy, addr, expected):
    pl = probe(dev, addr << 8)
    ps = phy.reg_read(addr)
    check(pl == ps == expected, f"0x{addr:03x}: PL={pl:#x} PS={ps:#x} expected={expected:#x}")
    print(f"0x{addr:03x}: PL = PS = {pl:#04x}", flush=True)
    return pl


def acquire(iio, adc):
    channels = [adc.find_channel(f"voltage{i}", False) for i in (0, 1)]
    original = [ch.enabled for ch in channels]
    try:
        for ch in channels:
            ch.enabled = True
        check(adc.sample_size == 4, "expected interleaved little-endian int16 IQ")
        buf = iio.Buffer(adc, COUNT, False)
        try:
            buf.refill()  # discard first block after a source change
            buf.refill()
            data = bytes(buf.read())
            check(len(data) == COUNT * 4, "short ADC DMA block")
            return np.frombuffer(data, dtype="<i2").reshape(COUNT, 2)
        except (Exception, KeyboardInterrupt) as exc:
            # pylibiio's refill traceback holds self; release DMA before SPI cleanup.
            traceback.clear_frames(exc.__traceback__)
            raise
        finally:
            del buf
    finally:
        for ch, state in zip(channels, original):
            ch.enabled = state


def analyze(iq, tone):
    check(iq.shape == (COUNT, 2), "wrong IQ shape")
    check(np.all(np.ptp(iq.astype(np.int32), axis=0) > 0), "constant I or Q")
    z = iq[:, 0].astype(float) + 1j * iq[:, 1]
    z -= z.mean()
    power = abs(np.fft.fft(z)) ** 2
    peak = int(power.argmax())
    hz = float(np.fft.fftfreq(COUNT, 1 / FS)[peak])
    fraction = float(power[peak] / power.sum())
    at_tone = abs(abs(hz) - FS / 32) <= FS / COUNT and fraction > 0.8
    check(at_tone == tone, "missing Fs/32 test tone" if tone else "test tone still present")
    return dict(samples=COUNT, peak_hz=hz, peak_fraction=fraction,
                rms=float(np.sqrt(np.mean(abs(z) ** 2))))


def run(ctx, iio, out):
    phy = ctx.find_device("ad9361-phy")
    rx = ctx.find_device("ble-adv-rx")
    adc = ctx.find_device("cf-ad9361-lpc")
    check(phy and rx and adc and "rx_probe" in rx.attrs,
          "need Nano SPI/IQ PL and matching RAM driver; fixed-channel B3 cannot run this probe")
    tx = phy.find_channel("altvoltage1", True)
    check(tx.attrs["powerdown"].value.strip() == "1", "TX LO must already be off")
    result = dict(rate=FS, channel=37, layout="little-endian int16 I,Q")
    with tune(phy, rx, 37):
        readback(rx, phy, 0x037, 0x0A)
        readback(rx, phy, 0x3F6, 0)
        readback(rx, phy, 0x3F4, 0)
        check(probe(rx, 0x024700) & 2, "RX PLL not locked")
        try:
            probe(rx, 0x83F400 | TONE)
            readback(rx, phy, 0x3F4, TONE)
            test = acquire(iio, adc)
        finally:
            try:
                probe(rx, 0x83F400)
                readback(rx, phy, 0x3F4, 0)
            except Exception:
                # If PL control failed, still turn off RX injection over PS SPI.
                phy.reg_write(0x3F4, 0)
                check(phy.reg_read(0x3F4) == 0, "BIST cleanup failed")
                raise
        raw = acquire(iio, adc)
        check(tx.attrs["powerdown"].value.strip() == "1", "unexpected TX state")
        readback(rx, phy, 0x3F4, 0)
    out.mkdir(parents=True, exist_ok=False)
    print("IQ capture:", out, flush=True)
    np.save(out / "bist.npy", test)
    np.save(out / "adc.npy", raw)
    result["bist"] = analyze(test, True)
    result["adc"] = analyze(raw, False)
    (out / "results.json").write_text(json.dumps(result, indent=2) + "\n")
    print("SPI_IQ_PASS", out, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri")
    args = parser.parse_args()
    api = host()
    context = api.Context(args.uri or choose_usb(api.scan_contexts()))
    context.set_timeout(4000)
    run(context, api, Path("build") / datetime.now().strftime("iq-%Y%m%d-%H%M%S-%f"))

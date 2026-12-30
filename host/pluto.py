# SPDX-License-Identifier: Apache-2.0
"""Receive the Pluto 8 MSPS FPGA's little-endian slots over USB IIO."""

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import errno
import os
from struct import Struct
import sys
import time
import traceback

from doctor import choose_usb
from .records import DATA, STATUS, RECORD, RX_BAD_CRC, Record

LO = {37: 2_402_000_000, 38: 2_426_000_000, 39: 2_480_000_000}
# btle_regs.h: seq, channel, CRC flags, size, best phase, ticks, epoch, PDU, pad.
SLOT = Struct("<IBBBBQI42s2x")


@dataclass
class ScanPlan:
    """A single global hardware sequence, including bad CRCs and filtered PDUs."""
    mask: int = 7
    dwell_ms: int = 10
    previous: tuple | None = None
    follow: bool = False

    def __post_init__(self):
        if not 1 <= self.mask <= 7 or not 1 <= self.dwell_ms <= 1000:
            raise ValueError("scan mask must be 1..7 and dwell 1..1000 ms")
        self.channels = tuple(c for c in LO if self.mask & (1 << (c - 37)))

    def observe(self, channel, size, seq, ticks, epoch):
        if channel not in self.channels:
            raise ValueError(f"unexpected CH{channel} for mask {self.mask}")
        if not size:  # IIO heartbeat has no sequence or timestamp.
            return
        if self.previous is not None:
            old_ch, old_seq, old_ticks, old_epoch = self.previous
            delta = (epoch - old_epoch) & 0xffffffff
            distance = (seq - old_seq) & 0xffffffff
            if distance != 1:
                raise RuntimeError(f"global slot sequence discontinuity: {old_seq} -> {seq}")
            if ticks < old_ticks or delta >= 0x80000000:
                raise RuntimeError("scan timestamp or epoch moved backwards")
            expected = (self.channels.index(old_ch) + delta) % len(self.channels)
            if self.channels[expected] != channel:
                raise RuntimeError(f"epoch {epoch} does not match CH{channel}")
        self.previous = channel, seq, ticks, epoch


def normalize(raw, channel, drops=0, *, metadata=False):
    """Bridge native 16 MHz slots to our file/host format with 10 ns ticks."""
    if len(raw) != SLOT.size:
        raise ValueError("truncated ble-adv-rx slot")
    seq, ch, flags, size, phase, ticks, epoch, data = SLOT.unpack(raw)
    if size > 42 or phase > 7 or (not isinstance(channel, ScanPlan) and ch != channel):
        raise ValueError(f"unexpected slot header: ch={ch} size={size} phase={phase}")
    if isinstance(channel, ScanPlan):
        channel.observe(ch, size, seq, ticks, epoch)
    kind = STATUS if size == 0 else DATA if flags == 3 else RX_BAD_CRC
    values = (1, kind, ch, size, seq, (ticks * 25 + 2) // 4, drops, data, b"\0\0")
    if metadata:
        return Record(*values, hw_ticks=ticks, phase=phase, epoch=epoch)
    return RECORD.pack(*values)


def _write(attr, expected, *, tolerance_hz=0):
    attr.value = str(expected)
    actual = attr.value.strip()
    if tolerance_hz and actual.isdecimal() and abs(int(actual) - int(expected)) <= tolerance_hz:
        return
    if actual != str(expected):
        raise RuntimeError(f"IIO readback mismatch: expected {expected}, got {actual}")


def _attr(device, channel, name, output=False):
    ch = device.find_channel(channel, output)
    if ch is None or name not in ch.attrs:
        raise RuntimeError(f"missing {device.name}/{channel}/{name}")
    return ch.attrs[name]


def _rx_settings(phy):
    return [
        (_attr(phy, "voltage0", "sampling_frequency"), 8_000_000),
        (_attr(phy, "voltage0", "rf_bandwidth"), 2_000_000),
        (_attr(phy, "voltage0", "gain_control_mode"), "fast_attack"),
    ]


@contextmanager
def tune(phy, rx, channel):
    """Set a fixed RX channel. Restore RX controls on failure or exit. Never enable TX."""
    # The AD9363 fractional synthesizer reports 2,401,999,998 Hz after a
    # 2,402,000,000 Hz request on the Nano. Only the RX LO has this allowance.
    rx_lo = _attr(phy, "altvoltage0", "frequency", True)
    settings = _rx_settings(phy) + [(rx_lo, LO[channel])]
    powerdown = _attr(phy, "altvoltage1", "powerdown", True)
    previous = [attr.value.strip() for attr, _ in settings]
    selector = rx.attrs["channel"]
    old_channel = selector.value.strip()
    # Claim the channel first. The kernel refuses changes during an active capture.
    _write(selector, channel)
    changed = []
    try:
        _write(powerdown, 1)
        for (attr, value), old in zip(settings, previous):
            if old != str(value):
                changed.append((attr, old))
                _write(attr, value, tolerance_hz=10 if attr is rx_lo else 0)
        time.sleep(0.010)
        if powerdown.value.strip() != "1":
            raise RuntimeError("TX LO is not powered down")
        yield
    finally:
        for attr, old in changed + [(selector, old_channel)]:
            try:
                _write(attr, old, tolerance_hz=10 if attr is rx_lo else 0)
            except (OSError, RuntimeError) as exc:
                print(f"Warning: restoring RX setting failed: {exc}", file=sys.stderr)


class SessionBoundary:
    """Ignore only pre-marker USB data; never mask errors after session start."""

    def __init__(self, previous):
        self.expected = ((previous + 1) & 0xffffffff) or 1
        self.remaining = 512  # one kernel buffer budget: 128 x four slots

    def accept(self, raw):
        if self.expected is None:
            return True
        if raw[6] == 0 and raw[20:24] == b"S5RX" and int.from_bytes(raw[:4], "little") == self.expected:
            self.expected = None
        elif self.remaining:
            self.remaining -= 1
        else:
            raise RuntimeError("missing FPGA scan session marker")
        return False


def _stream(buf, rx, channel, duration_s=None, boundary=None, metadata=False):
    # pylibiio 0.26 closes a buffer on its last reference. An exception in
    # refill() or in a health check can retain it via traceback frame locals,
    # keeping the device busy while tune() restores the previous channel.
    try:
        yield from _read_slots(buf, rx, channel, duration_s, boundary, metadata)
    except (Exception, KeyboardInterrupt) as exc:
        traceback.clear_frames(exc.__traceback__)
        raise
    finally:
        del buf


def _read_slots(buf, rx, channel, duration_s, boundary=None, metadata=False):
    finishing = False
    link = None
    if isinstance(channel, ScanPlan) and channel.follow:
        from .link import LinkDecoder
        link = LinkDecoder(channel.channels)
    last_check = 0.
    drops = 0
    deadline = None if duration_s is None else time.monotonic() + duration_s
    while True:
        buf.refill()
        block = buf.read()
        if not block or len(block) % SLOT.size:
            raise RuntimeError(f"bad IIO transfer size {len(block)}")
        now = time.monotonic()
        done = deadline is not None and now >= deadline
        if done or now - last_check >= 1.0:
            last_check = now
            values = {k: int(rx.attrs[k].value) for k in
                      ("queue_drops", "host_drops", "iq_overflows", "fault", "io_errors")}
            if values["fault"] or values["io_errors"] or values["iq_overflows"]:
                raise RuntimeError(f"unreliable FPGA receiver: {values}")
            drops = (values["queue_drops"] + values["host_drops"]) & 0xFFFFFFFF
        for offset in range(0, len(block), SLOT.size):
            raw = block[offset:offset + SLOT.size]
            if boundary is None or boundary.accept(raw):
                if link is not None:
                    record = link.feed(raw, drops)
                    if record is not None:
                        yield record
                        if finishing:
                            return
                else:
                    yield normalize(raw, channel, drops, metadata=metadata)
        if done:
            if boundary is not None and boundary.expected is not None:
                raise RuntimeError("no marker before scan deadline")
            # A finite capture may stop in the middle of a PDU. Do not
            # publish a truncated frame; finish the already started LL PDU.
            if link is None or not link.partial:
                return
            if now >= deadline + 1:
                link.finish()
            finishing = True


def iio_context(uri=None):
    native = Path(sys.prefix) / "iio" / "Windows-VS-2019-x64"
    if sys.platform == "win32" and native.is_dir() and str(native) not in os.environ["PATH"].split(os.pathsep):
        os.environ["PATH"] = str(native) + os.pathsep + os.environ["PATH"]
    import iio

    uri = uri or choose_usb(iio.scan_contexts())
    ctx = iio.Context(uri)
    ctx.set_timeout(4000)
    return iio, ctx


def scan_modes():
    """Extcap discovery must never tune, claim SPI or open a buffer."""
    try:
        _, ctx = iio_context()
        rx = ctx.find_device("ble-adv-rx")
        if rx and "scan_stream_v2" in rx.attrs and ctx.find_device("ad9361-phy"):
            return (True, "hr_follow" in rx.attrs)
    except (RuntimeError, ValueError, ImportError, OSError):
        pass
    return False, False


def scan_available(*, follow=False):
    scan, link = scan_modes()
    return link if follow else scan


@contextmanager
def arm_scan(phy, rx, plan):
    follow = isinstance(plan, ScanPlan) and plan.follow
    if follow and "hr_follow" not in rx.attrs:
        raise RuntimeError("HR Follow needs the matched link bitstream and driver")
    if "scan_stream_v2" not in rx.attrs:
        raise RuntimeError("Auto Scan requires the continuous scan driver with board-side recovery")
    if _attr(phy, "altvoltage1", "powerdown", True).value.strip() != "1":
        raise RuntimeError("Auto Scan requires TX LO powered down")
    ctl = rx.attrs["scan_stream_v2"]
    # The board snapshots the original LO and profiles, prepares slot 2,
    # and restores them when the IIO buffer closes, even on extcap termination.
    # A terminated extcap can leave iiod closing the previous USB stream.
    # Wait for its release, never override a different active session.
    deadline = time.monotonic() + 4
    while int(ctl.value) != 0:
        if time.monotonic() >= deadline:
            raise RuntimeError("Another RX stream is active")
        time.sleep(0.05)
    if phy.reg_read(0x25a) != 0:
        raise RuntimeError("RX Fast Lock already active; stop other RX clients first")
    # After a cold boot the PHY can still be at 30.72 MSPS. Keep the
    # dedicated RX path at the FPGA rate across buffer lifetimes. The
    # kernel owns LO and profile calibration; do this before arming it.
    settings = _rx_settings(phy)
    for attr, value in settings:
        if attr.value.strip() != str(value):
            _write(attr, value)
    for attr, value in settings:
        if attr.value.strip() != str(value):
            raise RuntimeError(f"RX configuration changed before scan: expected {value}")
    armed = False
    try:
        if isinstance(plan, ScanPlan):
            mask, ms = plan.mask, plan.dwell_ms
        else:
            # A single bit and zero dwell select true fixed RX, no recalls.
            mask, ms = 1 << (plan - 37), 0
        ctl.value = f"{mask} {ms}" + (" 1" if follow else "")
        armed = True
        if int(ctl.value) != mask:
            raise RuntimeError("driver did not arm the requested scan mask")
        yield
    finally:
        if armed:
            # iiod can acknowledge USB close a few ms before predisable exits.
            deadline = time.monotonic() + 2
            while int(ctl.value) == mask:
                try:
                    ctl.value = "0"
                    break
                except OSError as exc:
                    if exc.errno != errno.EBUSY or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.02)


@contextmanager
def pluto_records(uri, channel, *, duration_s=None, scan_mask=7, dwell_ms=10, metadata=False):
    follow = channel == "follow"
    if follow or channel == "auto":
        channel = ScanPlan(scan_mask, dwell_ms, follow=follow)
    elif channel not in LO:
        raise ValueError("expected CH37, CH38, CH39, auto or follow")
    iio, ctx = iio_context(uri)
    rx = ctx.find_device("ble-adv-rx")
    phy = ctx.find_device("ad9361-phy")
    if phy is None or rx is None:
        raise RuntimeError(f"{uri}: need ad9361-phy and ble-adv-rx. Found "
                           f"{[d.name for d in ctx.devices]}. Check doctor.py. "
                           "For the UIO firmware use --ndjson.")
    required = {"channel", "queue_drops", "host_drops", "fault", "io_errors", "iq_overflows"}
    if not required.issubset(rx.attrs):
        raise RuntimeError("incompatible ble-adv-rx driver")
    scan = rx.find_channel("count0", False)
    if scan is None:
        raise RuntimeError("missing in_count0 scan channel")
    scan.enabled = True
    try:
        if rx.sample_size != SLOT.size:
            raise RuntimeError(f"expected one 64-byte slot, got {rx.sample_size} bytes")
        managed = isinstance(channel, ScanPlan) or "fixed_stream_v2" in rx.attrs
        config = arm_scan if managed else tune
        if managed and "scan_stream_v2" in rx.attrs:
            # Keep USB blocks small for latency, but provide kernel headroom
            # for a reader which stops abruptly at the end of a Windows capture.
            rx.set_kernel_buffers_count(128)
            ctx.set_timeout(8000 if follow else 1500)
        with config(phy, rx, channel):
            # Idle heartbeat every 100 ms bounds wait for a block. No raw IQ transfer.
            marker = rx.attrs.get("scan_stream_id") if managed else None
            boundary = SessionBoundary(int(marker.value)) if marker is not None else None
            buf = iio.Buffer(rx, 4, False)
            stream = _stream(buf, rx, channel, duration_s, boundary, metadata)
            try:
                yield stream
            finally:
                stream.close()
                del buf  # release the buffer before restoring PHY attributes
    finally:
        scan.enabled = False

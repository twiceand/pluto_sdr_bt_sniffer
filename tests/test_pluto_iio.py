# SPDX-License-Identifier: Apache-2.0
"""Exercise the FPGA-slot to host adapter without touching a physical radio."""
import io
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace as NS
import sys
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import doctor
from host.pluto import SLOT, ScanPlan, arm_scan, normalize, pluto_records, _stream, tune
from host.records import RECORD, Record, STATUS

GOOD = bytes.fromhex("420d0605040302c10609506c75746f14f5bc")


def slot(ch, seq=9, flags=3, tick=16_000_000):
    return SLOT.pack(seq, ch, flags, len(GOOD), 4, tick, 1, GOOD)


def attrs(**values):
    return {k: NS(value=str(v)) for k, v in values.items()}


class FakeIIO:
    def __init__(self):
        self.scan = NS(enabled=False)
        self.chan = NS(attrs=attrs(sampling_frequency=3_000_000, gain_control_mode="manual",
                                   rf_bandwidth=1_000_000))
        self.lo = NS(attrs=attrs(frequency=2_401_000_000))
        self.tx = NS(attrs=attrs(powerdown=0))
        self.phy = NS(name="ad9361-phy", find_channel=lambda key, out: {
            ("voltage0", False): self.chan,
            ("altvoltage0", True): self.lo,
            ("altvoltage1", True): self.tx,
        }[(key, out)])
        self.rx = NS(name="ble-adv-rx", sample_size=64,
                     find_channel=lambda key, out: self.scan if key == "count0" and not out else None,
                     attrs=attrs(channel=37, io_errors=0, host_drops=1, queue_drops=2,
                                 fault=0, iq_overflows=0))
        self.devices = [self.rx, self.phy]
        self.ctx = NS(attrs={}, devices=self.devices, set_timeout=lambda t: None,
                      find_device=lambda name: next((d for d in self.devices if d.name == name), None))

    def Context(self, uri):
        return self.ctx

    def Buffer(self, rx, count, cyclic):
        return NS(refill=lambda: None, read=lambda: slot(int(rx.attrs["channel"].value)))


class PlutoIIOTests(TestCase):
    def test_follow_checks_idle_and_rx_readback_before_arming(self):
        hw = FakeIIO()
        hw.tx.attrs["powerdown"].value = "1"
        ctl = NS(value="0")
        hw.rx.attrs.update(scan_stream_v2=ctl, hr_follow=NS(value="1"))
        plan = ScanPlan(follow=True)
        hw.phy.reg_read = lambda reg: 1
        with self.assertRaisesRegex(RuntimeError, "Fast Lock"), arm_scan(hw.phy, hw.rx, plan):
            self.fail("competing RX client")
        self.assertEqual(hw.chan.attrs["sampling_frequency"].value, "3000000")
        hw.phy.reg_read = lambda reg: 0
        with patch("host.pluto._write") as write:
            with self.assertRaisesRegex(RuntimeError, "8000000"), arm_scan(hw.phy, hw.rx, plan):
                self.fail("unverified clock")
            self.assertEqual(write.call_count, 3)
        self.assertEqual(ctl.value, "0")
        self.assertEqual(hw.lo.attrs["frequency"].value, "2401000000")

    def test_only_rx_lo_allows_small_pll_rounding(self):
        class Rounded:
            def __init__(self, offset):
                self.offset = offset
                self._value = "2400000000"

            @property
            def value(self):
                return self._value

            @value.setter
            def value(self, requested):
                self._value = str(int(requested) + (0 if requested == "2400000000" else self.offset))

        hw = FakeIIO()
        hw.lo.attrs["frequency"] = Rounded(-2)
        with tune(hw.phy, hw.rx, 37):
            self.assertEqual(hw.lo.attrs["frequency"].value, "2401999998")
        self.assertEqual(hw.lo.attrs["frequency"].value, "2400000000")
        hw.lo.attrs["frequency"] = Rounded(25)
        with self.assertRaisesRegex(RuntimeError, "readback mismatch"), tune(hw.phy, hw.rx, 37):
            self.fail("large tuning error accepted")
        hw.chan.attrs["sampling_frequency"] = Rounded(-2)
        with self.assertRaisesRegex(RuntimeError, "readback mismatch"), tune(hw.phy, hw.rx, 37):
            self.fail("sample clock must remain exact")

    def test_bounded_live_read_drains_final_block(self):
        hw = FakeIIO()
        buf = NS(refill=lambda: None, read=lambda: slot(37) + slot(37, seq=10))
        with patch("host.pluto.time.monotonic", side_effect=[20.0, 21.1]):
            rows = list(_stream(buf, hw.rx, 37, 1.0))
        self.assertEqual([Record(*RECORD.unpack(row)).seq for row in rows], [9, 10])

    def test_slot_layout_and_time(self):
        for ch in (37, 38, 39):
            record = Record(*RECORD.unpack(normalize(slot(ch), ch, drops=2)))
            self.assertEqual((record.ticks, record.seq, record.drops), (100_000_000, 9, 2))
            self.assertEqual(record.packet, GOOD)
            self.assertIsNone(record.error())
            self.assertEqual(Record(*RECORD.unpack(normalize(slot(ch, flags=1), ch))).error(), "crc")
        with self.assertRaises(ValueError):
            normalize(slot(39), 38)
        with self.assertRaises(ValueError):
            normalize(slot(39)[:-1], 39)
        heart = SLOT.pack(0, 38, 0, 0, 0, 0, 0, b"")
        self.assertEqual(Record(*RECORD.unpack(normalize(heart, 38))).kind, STATUS)

    def test_receiver_configuration_cleanup_and_counters(self):
        hw = FakeIIO()
        with patch.dict(sys.modules, {"iio": hw}):
            with pluto_records("usb:test", 38) as stream:
                self.assertTrue(hw.scan.enabled)
                self.assertEqual(hw.lo.attrs["frequency"].value, "2426000000")
                self.assertEqual(hw.chan.attrs["sampling_frequency"].value, "8000000")
                self.assertEqual(hw.chan.attrs["rf_bandwidth"].value, "2000000")
                self.assertEqual(hw.chan.attrs["gain_control_mode"].value, "fast_attack")
                self.assertEqual(Record(*RECORD.unpack(next(stream))).drops, 3)
        self.assertFalse(hw.scan.enabled)
        self.assertEqual(hw.chan.attrs["sampling_frequency"].value, "3000000")
        self.assertEqual(hw.lo.attrs["frequency"].value, "2401000000")
        self.assertEqual(hw.tx.attrs["powerdown"].value, "1")
        self.assertEqual(hw.rx.attrs["channel"].value, "37")

    def test_fail_before_tuning_on_wrong_image(self):
        hw = FakeIIO()
        hw.devices.remove(hw.rx)
        with patch.dict(sys.modules, {"iio": hw}), self.assertRaisesRegex(RuntimeError, "ble-adv-rx"):
            with pluto_records("usb:test", 39):
                self.fail()
        self.assertEqual(hw.tx.attrs["powerdown"].value, "0")

    def test_release_buffer_before_retune_on_error(self):
        for refill_error in (True, False):
            with self.subTest(refill_error=refill_error):
                hw = FakeIIO()
                selector = hw.rx.attrs["channel"]
                released = []

                class Buffer:
                    def __init__(self, *args):
                        pass

                    def refill(self):
                        if refill_error:
                            raise OSError("timeout")

                    def read(self):
                        return slot(38)

                    def __del__(self):
                        released.append(selector.value)

                hw.Buffer = Buffer
                hw.rx.attrs["iq_overflows"].value = "1"
                with patch.dict(sys.modules, {"iio": hw}), self.assertRaises(
                        OSError if refill_error else RuntimeError):
                    with pluto_records("usb:test", 38) as stream:
                        next(stream)
                self.assertEqual(released, ["38"])
                self.assertEqual(selector.value, "37")

    def test_read_only_doctor_and_rx_fault(self):
        hw = FakeIIO()
        with redirect_stdout(io.StringIO()):
            self.assertTrue(doctor.check_devices(hw, "usb:test", ble=True))
        self.assertFalse(hw.scan.enabled)
        self.assertEqual(hw.tx.attrs["powerdown"].value, "0")
        hw.rx.attrs["fault"].value = "4"
        with patch.dict(sys.modules, {"iio": hw}), self.assertRaisesRegex(RuntimeError, "unreliable"):
            with pluto_records("usb:test", 37) as stream:
                next(stream)
        self.assertFalse(hw.scan.enabled)
        self.assertEqual(hw.chan.attrs["gain_control_mode"].value, "manual")

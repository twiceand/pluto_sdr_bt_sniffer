# SPDX-License-Identifier: Apache-2.0
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from host import spi_iq as dut


class ProbeTests(unittest.TestCase):
    def test_tone_and_live(self):
        n = np.arange(dut.COUNT)
        tone = 1000 * np.exp(2j * np.pi * n / 32)
        iq = np.column_stack((tone.real, tone.imag)).astype("<i2")
        self.assertEqual(dut.analyze(iq, True)["peak_hz"], 250000)
        self.assertEqual(dut.analyze(iq[:, ::-1], True)["peak_hz"], -250000)
        with self.assertRaises(RuntimeError):
            dut.analyze(iq, False)
        with self.assertRaises(RuntimeError):
            dut.analyze(iq * 0, False)
        noise = np.random.default_rng(22).integers(-32, 32, iq.shape, dtype=np.int16)
        self.assertLess(dut.analyze(noise, False)["peak_fraction"], 0.1)
        with self.assertRaises(RuntimeError):
            dut.analyze(noise, True)

    def test_disable_even_if_dma_times_out(self):
        phy, rx, ctx = Mock(), Mock(), Mock()
        phy.find_channel.return_value.attrs = {"powerdown": SimpleNamespace(value="1")}
        rx.attrs = {"rx_probe": object()}
        ctx.find_device.side_effect = [phy, rx, Mock()]
        with patch.object(dut, "tune", return_value=nullcontext()), \
             patch.object(dut, "readback"), \
             patch.object(dut, "probe", return_value=2) as probe, \
             patch.object(dut, "acquire", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                dut.run(ctx, Mock(), None)
            self.assertEqual([call.args[1] for call in probe.call_args_list],
                             [0x024700, 0x83F41B, 0x83F400])

    def test_reject_old_image(self):
        ctx = Mock()
        ctx.find_device.side_effect = [Mock(), SimpleNamespace(attrs={}), Mock()]
        with self.assertRaisesRegex(RuntimeError, "fixed-channel B3"):
            dut.run(ctx, Mock(), None)

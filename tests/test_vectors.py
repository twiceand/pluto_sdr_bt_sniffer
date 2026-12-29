# SPDX-License-Identifier: Apache-2.0
"""Check the synthetic RF fixtures independently of the production decoder."""

import unittest

import numpy as np

if __package__:
    from .vectors import air_bytes, crc24, make_iq, make_pdu, whiten
else:
    from vectors import air_bytes, crc24, make_iq, make_pdu, whiten


class TestVectors(unittest.TestCase):
    def test_pdu_crc(self):
        # Reference values independently computed with scapy BTLE.compute_crc.
        self.assertEqual(make_pdu().hex(), "42100123456789c00201060609506c75746f")
        self.assertEqual(crc24(make_pdu()).hex(), "529017")
        self.assertEqual(crc24(make_pdu(b"")).hex(), "8a99af")
        self.assertEqual(len(make_pdu(bytes(31))), 39)
        with self.assertRaises(ValueError):
            make_pdu(bytes(32))

    def test_whitening(self):
        # Bluetooth Core 6.0, Vol 6, Part C, whitening sequence table.
        # Pack each group of eight transmitted bits into an octet LSB first.
        for channel, expected in ((37, "8dd257a13da766b0"), (38, "d6c5442059dee18f"),
                                  (39, "1f374a5f85f69c9a")):
            with self.subTest(channel=channel):
                self.assertEqual(whiten(bytes(8), channel).hex(), expected)
        with self.assertRaises(ValueError):
            whiten(bytes(8), 36)

    def test_frame(self):
        pdu = make_pdu()
        frame = air_bytes(pdu, 37)
        self.assertEqual(frame[:5].hex(), "aad6be898e")
        self.assertEqual(whiten(frame[5:], 37), pdu + crc24(pdu))
        bad = air_bytes(pdu, 37, corrupt_crc=True)
        self.assertEqual(int.from_bytes(bad, "little") ^ int.from_bytes(frame, "little"),
                         1 << (8 * (len(frame) - 3)))

    def test_iq_polarity_and_frequency(self):
        pdu = make_pdu()
        iq = make_iq(pdu, 38, cfo_hz=80_000, snr_db=np.inf, prefix=9, suffix=2)
        self.assertEqual(iq.dtype, np.complex64)
        self.assertEqual(len(iq), 9 + 26 * 8 * 4 + 2)
        burst = iq[9:-2]
        hz = np.angle(burst[1:] * burst[:-1].conj()) * (4e6 / (2 * np.pi))
        # A negative first symbol, then alternating preamble, then AA bit 0.
        np.testing.assert_array_equal(hz[1:36:4] > 80_000, [0, 1, 0, 1, 0, 1, 0, 1, 0])
        self.assertAlmostEqual(float(hz.max()), 330_000, delta=1)
        self.assertAlmostEqual(float(hz.min()), -170_000, delta=1)

    def test_seed_and_inversion(self):
        pdu = make_pdu()
        iq = make_iq(pdu, 39)
        np.testing.assert_array_equal(make_iq(pdu, 39, invert=True), iq.conj())
        self.assertFalse(np.array_equal(iq, make_iq(pdu, 39, seed=2)))


if __name__ == "__main__":
    unittest.main()

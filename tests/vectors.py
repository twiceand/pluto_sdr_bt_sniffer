# SPDX-License-Identifier: Apache-2.0
"""Independent, in-memory LE 1M ADV_NONCONN_IND fixtures for receiver tests."""

import numpy as np


def make_pdu(payload=b"\x02\x01\x06\x06\x09Pluto", address=bytes.fromhex("0123456789c0")):
    """Return header, random static AdvA (in wire order), and legacy AdvData."""
    if len(address) != 6 or address[-1] & 0xC0 != 0xC0:
        raise ValueError("expected six bytes for a random static address in wire order")
    if len(payload) > 31:
        raise ValueError("legacy AdvData exceeds 31 bytes")
    return bytes((0x42, 6 + len(payload))) + address + payload


def crc24(pdu):
    """Clock the unreflected LE polynomial with PDU bits LSB first."""
    state = 0x555555
    for octet in pdu:
        for bit in range(8):
            feedback = (state >> 23) ^ ((octet >> bit) & 1)
            state = (state << 1) & 0xFFFFFF
            if feedback:
                state ^= 0x65B
    # CRC bit 23 is sent first, so it occupies bit 0 in the first wire byte.
    return int(f"{state:024b}"[::-1], 2).to_bytes(3, "little")


def whiten(data, channel):
    """Seven-stage LE whitener, indexed by logical primary advertising channel."""
    if channel not in (37, 38, 39):
        raise ValueError("expected channel 37, 38, or 39")
    stages = [(channel >> bit) & 1 for bit in range(6)] + [1]
    result = bytearray(data)
    for i in range(len(result)):
        for bit in range(8):
            feedback = stages.pop(0)
            result[i] ^= feedback << bit
            stages.append(feedback)
            stages[2] ^= feedback
    return bytes(result)


def air_bytes(pdu, channel, *, corrupt_crc=False):
    """Pack preamble, access address, and whitened PDU + CRC in wire order."""
    crc = bytearray(crc24(pdu))
    if corrupt_crc:
        crc[0] ^= 1
    return bytes.fromhex("aa d6 be 89 8e") + whiten(pdu + crc, channel)


def make_iq(pdu, channel, *, sps=4, cfo_hz=0., snr_db=25., prefix=128, suffix=128,
            seed=1, corrupt_crc=False, invert=False):
    """Complex baseband GFSK burst, BT=0.5, h=0.5. Padding is in samples.

    Sample rate is sps MHz. snr_db is the ratio of unit signal power to
    complex noise power during the burst. Use np.inf to suppress noise.
    """
    frame = air_bytes(pdu, channel, corrupt_crc=corrupt_crc)
    bits = np.unpackbits(np.frombuffer(frame, dtype=np.uint8), bitorder="little")
    nrz = np.repeat(2.0 * bits - 1.0, sps)
    # Gaussian low-pass with -3 dB at half the symbol rate.
    t = np.arange(-2 * sps, 2 * sps + 1) / sps
    kernel = np.exp(-0.5 * (np.pi * t) ** 2 / np.log(2))
    shaped = np.convolve(nrz, kernel / kernel.sum(), mode="same")
    frequency = 250_000 * shaped + cfo_hz
    phase = np.cumsum(frequency) * (2 * np.pi / (sps * 1e6))
    burst = np.pad(np.exp(1j * phase), (prefix, suffix))
    rng = np.random.default_rng(seed)
    noise = rng.normal(size=len(burst)) + 1j * rng.normal(size=len(burst))
    iq = (burst + noise * (10 ** (-snr_db / 20) / np.sqrt(2))).astype(np.complex64)
    return iq.conj() if invert else iq

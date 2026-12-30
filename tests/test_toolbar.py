# SPDX-License-Identifier: Apache-2.0
from io import BytesIO
from unittest import TestCase
from unittest.mock import Mock, patch

from host.capture import Stats, capture
from host.records import DATA, Record, crc24
from host.toolbar import ADD, ALL, CLEAR, DEVICE, INIT, REMOVE, SET, DeviceList, advertiser, read_command, send


def frame(header, body, seq=0):
    raw = bytes((header, len(body))) + body
    packet = raw + crc24(raw)
    return Record(1, DATA, 37, len(packet), seq, 10, 0, packet, bytes(2))


A = bytes.fromhex("0605040302c1")
B = bytes.fromhex("112233445566")
KEY = "c1:02:03:04:05:06 random"


class ToolbarTests(TestCase):
    def setUp(self):
        self.messages = []
        self.devices = DeviceList(lambda cmd, value: self.messages.append((cmd, value)))

    def test_device_address_and_request_direction(self):
        self.assertEqual(advertiser(frame(0x41, A+B)), KEY)
        self.assertEqual(advertiser(frame(0x85, B+A+bytes(22))), KEY)
        self.assertEqual(advertiser(frame(0x83, B+A)), KEY)
        self.devices.control(DEVICE, SET, KEY.encode())
        self.devices.control(255, INIT, b"")
        self.assertTrue(self.devices(frame(0x40, A)))
        self.assertFalse(self.devices(frame(0, A)))
        self.assertTrue(self.devices(frame(0x85, B+A+bytes(22))))
        self.assertFalse(self.devices(frame(0x45, A+B+bytes(22))))
        self.devices.control(DEVICE, SET, b"all")
        self.assertTrue(self.devices(frame(0, B)))

    def test_names_filtering_and_clear(self):
        self.devices(frame(0x40, A))
        self.devices(frame(0x44, A+b"\x06\x09A\0B\nC"))
        self.devices(frame(0x40, A))
        self.assertEqual(self.messages, [(ADD, KEY+"\0"+KEY), (ADD, KEY+"\0ABC  "+KEY)])
        self.devices.control(DEVICE, SET, KEY.encode())
        self.assertFalse(self.devices(frame(2, B)))
        self.assertEqual(len(self.devices.devices), 2)
        self.devices.control(CLEAR, SET, b"")
        self.assertEqual(self.devices.selected, ALL)
        self.assertFalse(self.devices.devices)
        self.assertEqual(self.messages[-3:], [(REMOVE, ""), (ADD, "all\0All advertising devices"), (SET, ALL)])

    def test_eviction_keeps_selected(self):
        with patch("host.toolbar.MAX_DEVICES", 2):
            self.devices(frame(0x40, A))
            self.devices.control(DEVICE, SET, KEY.encode())
            self.devices(frame(0, B))
            self.devices(frame(0, bytes(6)))
        self.assertIn(KEY, self.devices.devices)
        self.assertEqual(len(self.devices.devices), 2)

    def test_transport_accounting_precedes_filter(self):
        stats = {37: Stats()}
        self.devices.control(DEVICE, SET, KEY.encode())
        rows = [(frame(0x40, A, 0), 1, None), (frame(0, B, 1), 2, None),
                (frame(0, bytes(6), 2), 3, "crc"), (frame(0x85, B+A+bytes(22), 3), 4, None)]
        writer = Mock()
        capture(rows, writer, live=True, quiet=True, stats=stats, binary=True, device_filter=self.devices)
        s = stats[37]
        self.assertEqual((s.packets, s.connect_ind, s.bad_crc, s.gaps), (2, 1, 1, 0))
        self.assertEqual(len(self.devices.devices), 2)

    def test_partial_utf8_control_frames(self):
        class ShortRead(BytesIO):
            def read(self, n):
                return super().read(min(n, 2))
        pipe = ShortRead()
        send(pipe, ADD, "id\0心率")
        self.assertEqual(pipe.getvalue()[:6], b"T\0\0\x0b\0\x02")
        pipe.seek(0)
        self.assertEqual(read_command(pipe), (DEVICE, ADD, "id\0心率".encode()))
        with self.assertRaises(EOFError):
            read_command(pipe)
        with self.assertRaises(ValueError):
            read_command(BytesIO(b"T\0\0\x01\0\x01"))

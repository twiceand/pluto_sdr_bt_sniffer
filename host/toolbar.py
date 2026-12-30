# SPDX-License-Identifier: Apache-2.0
"""Wireshark extcap advertising-device selector shared by both Pluto interfaces."""

from collections import OrderedDict
from contextlib import contextmanager
import os
import re
from struct import Struct
from threading import Event, Lock, Thread

from .records import CONNECT_IND, SCAN_REQ, local_name

DEVICE, CLEAR = 0, 1
INIT, SET, ADD, REMOVE = range(4)
ALL = "all"
MAX_DEVICES = 256
HEADER = Struct(">BBHBB")
KEY = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2} (?:public|random)")


def advertise_controls():
    print("control {number=0}{type=selector}{display=Device}"
          "{tooltip=Capture new packets from the selected advertiser only}")
    print("control {number=1}{type=button}{display=Clear}"
          "{tooltip=Clear the device list and resume all advertisers}")
    print("value {control=0}{value=all}{display=All advertising devices}{default=true}")


def advertiser(record):
    """AdvA and its address type, not InitA, ScanA or the directed TargetA."""
    request = record.pdu_type in (CONNECT_IND, SCAN_REQ)
    offset = 8 if request else 2
    addr = record.packet[offset:offset + 6][::-1].hex(":")
    random = record.data[0] & (0x80 if request else 0x40)
    return addr + (" random" if random else " public")


class DeviceList:
    """Called only after validation and transport accounting, before PCAP emission."""

    def __init__(self, notify):
        self.notify = notify
        self.devices = OrderedDict()
        self.selected = ALL
        self.lock = Lock()

    def control(self, number, command, payload):
        with self.lock:
            if number == DEVICE and command == SET:
                value = payload.split(b"\0", 1)[0].decode("ascii", "replace").lower()
                if value == ALL or KEY.fullmatch(value):
                    self.selected = value
            elif command == INIT or (number == CLEAR and command == SET):
                if command != INIT:
                    self.selected = ALL
                self.devices.clear()
                self.notify(REMOVE, "")
                self.notify(ADD, ALL + "\0All advertising devices")
                if self.selected != ALL:
                    self.devices[self.selected] = ""
                    self.notify(ADD, self.selected + "\0" + self.selected)
                self.notify(SET, self.selected)

    def __call__(self, record):
        if record.link_aa is not None:
            from .link import ADVERTISER
            with self.lock:
                return self.selected in (ALL, ADVERTISER)
        key = advertiser(record)
        with self.lock:
            # Keep discovering while filtered. A scan response may be the first
            # packet containing the name. Never parse addresses or LLData as AD.
            old = self.devices.get(key)
            name = old or ""
            if not name and record.pdu_type in (0, 2, 4, 6):
                raw = local_name(record.packet[8:-3])
                name = "".join(c for c in raw if c.isprintable()).strip()
            if old is None or name != old:
                if old is None and len(self.devices) >= MAX_DEVICES:
                    victim = next(k for k in self.devices if k != self.selected)
                    del self.devices[victim]
                    self.notify(REMOVE, victim)
                self.devices[key] = name
                label = f"{name}  {key}" if name else key
                self.notify(ADD, key + "\0" + label)
            self.devices.move_to_end(key)
            return self.selected in (ALL, key)


def read_exact(pipe, size):
    data = bytearray()
    while len(data) < size:
        part = pipe.read(size - len(data))
        if not part:
            raise EOFError
        data.extend(part)
    return bytes(data)


def read_command(pipe):
    kind, high, size, number, command = HEADER.unpack(read_exact(pipe, HEADER.size))
    if kind != ord("T") or high or size < 2:
        raise ValueError("invalid extcap control header")
    return number, command, read_exact(pipe, size - 2)


def send(pipe, command, text):
    payload = text.encode("utf-8")
    message = HEADER.pack(ord("T"), 0, len(payload) + 2, DEVICE, command) + payload
    if pipe.write(message) != len(message):
        raise OSError("short extcap control write")


@contextmanager
def toolbar(control_in, control_out):
    if not control_in and not control_out:
        yield None  # TShark and pipe-only clients
        return
    if not control_in or not control_out:
        raise ValueError("both extcap control pipes are required")
    # Wireshark opens the capture pipe first, then control-out, then control-in.
    fd = os.open(control_out, os.O_WRONLY | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "wb", buffering=0) as out, open(control_in, "rb", buffering=0) as inp:
        devices = DeviceList(lambda cmd, value: send(out, cmd, value))
        ready = Event()
        stopped = Event()

        def listen():
            try:
                while not stopped.is_set():
                    number, command, payload = read_command(inp)
                    devices.control(number, command, payload)
                    if command == INIT:
                        ready.set()
            except (EOFError, OSError, ValueError):
                stopped.set()
                ready.set()

        Thread(target=listen, name="Pluto device selector", daemon=True).start()
        try:
            if not ready.wait(5) or stopped.is_set():
                raise RuntimeError("Wireshark toolbar did not initialize")
            yield devices
        finally:
            stopped.set()

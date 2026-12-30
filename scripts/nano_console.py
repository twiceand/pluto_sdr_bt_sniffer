# SPDX-License-Identifier: Apache-2.0
"""Serial transport for the connected Pluto NANO isolation image.

Commands run only on an identified Pluto login console. Do not store passwords.
Temporary filenames are restricted to the device RAM filesystem.
"""
import base64
import getpass
import hashlib
import re
import secrets
import sys
import time

import serial
from serial.tools import list_ports


LOGIN = b"pluto login: "
KERNEL = "6.1.0-23073-gf3da30df6004-dirty"
FIT_SHA = "ca336fac2e8dfcd941d70fa139da9abecc3bf9f2846bad53ba1beac8016cdead"


class Console:
    def __init__(self, port):
        devices = [p for p in list_ports.comports() if p.device == port and
                   (p.vid, p.pid) == (0x0456, 0xb673)]
        if len(devices) != 1:
            raise RuntimeError(f"{port} is not a unique connected Pluto USB console")
        self.io = serial.Serial(port, 115200, timeout=0.1, write_timeout=4)
        self.logged_in = False
        self.busy = False

    def _line(self, text):
        self.io.write(text.encode("ascii") + b"\r")

    def _read(self, until, seconds=4, *, login=False):
        end = time.monotonic() + seconds
        got = bytearray()
        while time.monotonic() < end:
            got.extend(self.io.read(min(max(1, self.io.in_waiting), 8192)))
            if login and (b"Login incorrect" in got or LOGIN in got):
                raise PermissionError("Pluto returned to the login prompt; no upgrade performed")
            if until in got:
                return bytes(got)
            if len(got) > 4_194_304:
                break
        raise TimeoutError("No complete response from Pluto console")

    def __enter__(self):
        try:
            greeting = self.io.read(256)
            if not greeting.strip():
                self._line("")
                greeting = self._read(LOGIN)
            if not greeting.endswith(LOGIN):
                raise RuntimeError("Need an idle Pluto login prompt")
            password = (getpass.getpass("Pluto serial password: ") if sys.stdin.isatty()
                        else sys.stdin.readline().rstrip("\r\n"))
            if not password:
                raise RuntimeError("Empty console password")
            self._line("root")
            self._read(b"Password:")
            self._line(password)
            try:
                self._read(b"# ", 12, login=True)
            except TimeoutError as exc:
                raise TimeoutError("No Pluto shell prompt after login; no upgrade performed") from exc
            self.logged_in = True
            if self.run("uname -r") != KERNEL:
                raise RuntimeError("Different kernel: stop before any RAM changes")
            return self
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *args):
        try:
            if self.logged_in and not self.busy and self.io.is_open:
                self._line("exit")
                self._read(LOGIN, 2)
        finally:
            self.io.close()

    def run(self, command, seconds=6):
        # Command echo may wrap at 80 columns. Frame both ends at line starts.
        if "\n" in command or len(command) > 810:
            raise ValueError("Unexpected serial command length")
        marker = secrets.token_hex(6)
        self.busy = True
        self._line("printf '\\nBEGIN%s\\n' " + marker + "; ( " + command +
                   " ); printf '\\nEND%s %s\\n' " + marker + " $?")
        data = self._read(b"\nEND" + marker.encode() + b" ", seconds)
        if not data.endswith(b"# "):
            data += self._read(b"# ", 2)
        self.busy = False
        data = data.replace(b"\r", b"")
        match = re.search(rb"\nBEGIN" + marker.encode() + rb"\n(.*?)\nEND" +
                          marker.encode() + rb" ([0-9]+)\n", data, re.DOTALL)
        if not match:
            raise RuntimeError("Malformed Pluto terminal response")
        value = match[1].decode("utf8", "replace").strip()
        if int(match[2]):
            raise RuntimeError(f"Board command failed ({int(match[2])}): {command}\n{value}")
        return value

    def check_image(self):
        if self.run("head -c 12198387 /dev/mtd3ro | sha256sum", 15).split()[0] != FIT_SHA:
            raise RuntimeError("Unexpected isolation FIT")
        self.run("grep -q '^rootfs / rootfs ' /proc/mounts && grep -q ' /tmp tmpfs ' /proc/mounts")
        self.run("test \"$(cat /sys/class/fpga_manager/fpga0/name)\" = 'Xilinx Zynq FPGA Manager'")
        self.run("test \"$(cat /sys/class/fpga_manager/fpga0/flags)\" = 0")
        self.run("test \"$(cat /sys/bus/spi/devices/spi0.0/modalias)\" = spi:ad9363a")

    def upload(self, data, name):
        if not re.fullmatch(r"[a-z0-9_.-]+", name) or not 0 < len(data) <= 2_500_000:
            raise ValueError("Invalid temporary file")
        digest = hashlib.sha256(data).hexdigest()
        dest = "/tmp/ble-" + digest[:12] + "-" + name
        if self.run(f"test -f {dest} && sha256sum {dest} || echo absent").split()[0] == digest:
            return dest
        encoded = base64.b64encode(data)
        marker = secrets.token_hex(6)
        # Only base64 characters go through the line discipline. Keep stdin
        # attached to the tty until the exact byte count has been consumed.
        self.busy = True
        self._line(
            "old=$(stty -g) && stty -echo -icanon min 1 time 0 && "
            f"printf '\\nREADY%s\\n' {marker} && head -c {len(encoded)} | base64 -d > {dest}; "
            "stty \"$old\"; printf '\\nSAVED%s\\n' " + marker
        )
        self._read(b"\nREADY" + marker.encode())
        for pos in range(0, len(encoded), 4096):
            chunk = encoded[pos:pos + 4096]
            if self.io.write(chunk) != len(chunk):
                raise IOError("Short write to USB serial")
        reply = self._read(b"\nSAVED" + marker.encode(), 12)
        if not reply.endswith(b"# "):
            self._read(b"# ", 2)
        self.busy = False
        if self.run(f"sha256sum {dest}").split()[0] != digest:
            raise IOError(f"SHA-256 mismatch for {name}")
        return dest

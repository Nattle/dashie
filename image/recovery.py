"""Read the known Car Thing eMMC user area through a RAM-loaded recovery monitor."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen

import firmware

PYUSB = "pyusb-1.3.1-py3-none-any.whl"
URL = "https://files.pythonhosted.org/packages/28/b8/27e6312e86408a44fe16bd28ee12dd98608b39f7e7e57884a24e8f29b573/" + PYUSB
DIGEST = "bf9b754557af4717fe80c2b07cc2b923a9151f5c08d17bdb5345dac09d6a0430"
BLOCK = 4 << 20
RAM = 0x1080000


def usb_backend(cache, approve):
    # PyUSB is pure Python. Keep the pinned wheel out of the system Python.
    wheel = cache / PYUSB
    if not wheel.exists():
        approve("Download PyUSB 1.3.1 from PyPI for the recovery reader?")
        cache.mkdir(parents=True, exist_ok=True)
        with urlopen(URL, timeout=30) as response:
            data = response.read(1 << 20)
        if hashlib.sha256(data).hexdigest() != DIGEST:
            raise ValueError("PyUSB download failed integrity verification.")
        with wheel.open("xb") as out:
            out.write(data)
    if hashlib.sha256(wheel.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Invalid cached PyUSB wheel.")
    sys.path.insert(0, str(wheel))
    import usb.core
    import usb.util
    from usb.backend import libusb1
    backend = libusb1.get_backend()
    if backend is None and sys.platform == "darwin":
        prefix = subprocess.check_output(["brew", "--prefix", "libusb"], text=True).strip()
        backend = libusb1.get_backend(find_library=lambda _: prefix + "/lib/libusb-1.0.dylib")
    if backend is None:
        raise ValueError("Install libusb 1.0 for recovery access.")
    return usb, backend


class Reader:
    def __init__(self, dev):
        self.dev = dev
        dev.default_timeout = 10000
        mode = bytes(dev.ctrl_transfer(0xc0, 0x20, 0, 0, 8))
        if mode != bytes.fromhex("00 07 00 10 00 00 00 00"):
            raise ValueError("Unexpected recovery mode. Disconnect and try again.")
        self.command("mmc dev 1")
        self.command("amlmmc key")

    def command(self, request):
        msg = request.encode("ascii") + b"\0"
        if self.dev.ctrl_transfer(0x40, 0x34, 0, 0, msg) != len(msg):
            raise OSError("Short USB request.")
        if not bytes(self.dev.read(0x81, 512)).startswith(b"success"):
            raise OSError("Recovery read failed: " + request)

    def read(self, start, size):
        if start % 512 or size % 512 or not 0 < size <= BLOCK:
            raise ValueError("Invalid eMMC read range.")
        self.command(f"mmc read {RAM:#x} {start // 512:#x} {size // 512:#x}")
        self.command(f"upload mem {RAM:#x} normal {size:#x}")
        result = bytearray()
        while len(result) < size:
            n = min(65536, size - len(result))
            # Amlogic READ_MEDIA uses a 16-bit size and a 4 KiB block count.
            self.dev.ctrl_transfer(0xc0, 0x33, n & 0xffff, (n + 4095) // 4096, 16)
            data = self.dev.read(0x81, n)
            if len(data) != n:
                raise OSError("Short recovery read.")
            result.extend(data)
        return result


def backup(reader, folder, total):
    """Keep partial and completed reads private and never replace an old backup."""
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".partial", delete=False) as out:
        path = Path(out.name)
        print("Reading eMMC user area to", path, flush=True)
        for start in range(0, total, BLOCK):
            size = min(BLOCK, total - start)
            data = reader.read(start, size)
            if len(data) != size or data != reader.read(start, size):
                raise OSError(f"eMMC read mismatch at {start}. Incomplete backup at {path}")
            out.write(data)
            digest.update(data)
            if start % (128 << 20) == 0:
                print(f"{start // (1 << 20)} MiB read and compared", flush=True)
        out.flush()
        os.fsync(out.fileno())
    image = path.with_suffix(".img")
    os.link(path, image)
    path.unlink()
    image.with_suffix(".sha256").write_text(f"{digest.hexdigest()}  {image.name}\n")
    print("User area saved to", image, "(excludes boot0, boot1 and boot configuration)")
    return image


def recover(bsp, approve, target, board=firmware.DEFAULT):
    root = bsp.parent
    if shutil.disk_usage(root).free < board.user_bytes + BLOCK:
        raise OSError("Insufficient space for the Car Thing user area backup.")
    usb, backend = usb_backend(root / "tools", approve)
    if b"--bulkcmd" not in subprocess.check_output(["flashthing-cli", "--help"]):
        raise ValueError("This reader needs FlashThing CLI with --bulkcmd support.")
    port = target()
    approve(f"Car Thing on {port}: load recovery into RAM and read the user area twice?")
    if target() != port:
        raise ValueError("USB device changed.")
    subprocess.run(["flashthing-cli", "--bulkcmd", "mmc dev 1"], check=True, timeout=90)
    vid, pid = board.usb_id
    devices = list(usb.core.find(find_all=True, idVendor=vid, idProduct=pid, backend=backend))
    if len(devices) != 1 or target(recovery=True) != port:
        raise ValueError("Recovery did not return on the same USB port.")
    dev = devices[0]
    try:
        image = backup(Reader(dev), root / "backups" / board.name, board.user_bytes)
    finally:
        usb.util.dispose_resources(dev)
    firmware.recover(bsp, image, None)

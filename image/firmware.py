"""Recover the supported Car Thing Bluetooth patch from owner-supplied data."""
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile


@dataclass(frozen=True)
class Board:
    name: str
    patch: str
    size: int
    digest: str
    marker: bytes
    usb_id: tuple
    user_bytes: int


CAR_THING = Board(
    "car-thing", "BCM20703A2.hcd", 44163,
    "7867d65f61d212be52d2dd0ccd5e152c48417d3bb2f0f11a93fbcf423b7fa206",
    b"DASHIE-CAR-THING-BCM20703A2-V1", (0x1b8e, 0xc003), 3959422976,
)
DEFAULT = CAR_THING
NAME, SIZE, SHA256 = DEFAULT.patch, DEFAULT.size, DEFAULT.digest
# HCI Write_RAM opcode and length of the first record in this revision.
HEADER = bytes.fromhex("4c fc 8b")
CHUNK = 4 * 1024 * 1024


def verified(data):
    return len(data) == SIZE and hashlib.sha256(data).hexdigest() == SHA256


def extract(stream):
    """Scan raw contiguous data, retaining candidates across read boundaries."""
    carry = b""
    while chunk := stream.read(CHUNK):
        block = carry + chunk
        start = block.find(HEADER)
        while 0 <= start <= len(block) - SIZE:
            data = block[start:start + SIZE]
            if verified(data):
                return data
            start = block.find(HEADER, start + 1)
        carry = block[-(SIZE - 1):]
    raise ValueError("No verified BCM20703A2 patch found. Try the original .hcd file "
                     "if the backup is fragmented, compressed or a different revision.")


# Run a fixed read-only search on an already accessible Linux device.
# Firmware names and locations vary. Return only files of the expected size.
READ_PATCH = r"""
for dir in /lib/firmware /usr/lib/firmware /etc/firmware /etc/bluetooth /vendor/firmware; do
    [ -d "$dir" ] || continue
    find "$dir/" -type f -iname '*.hcd' -size 44163c -exec cat '{}' ';'
done
"""


def from_ssh(host):
    if not re.fullmatch(r"(?:[a-zA-Z0-9_][\w.-]*@)?[a-zA-Z0-9][\w.-]*", host, re.ASCII):
        raise ValueError("Use an SSH host or user@host.")
    with subprocess.Popen(["ssh", "-T", "-o", "ConnectTimeout=10", host, READ_PATCH],
                          stdout=subprocess.PIPE) as proc:
        try:
            data = proc.stdout.read(16 * SIZE + 1)
            if len(data) > 16 * SIZE:
                raise ValueError("Unexpected amount of SSH output.")
            if proc.wait():
                raise ValueError("SSH firmware read failed. Check access or use a backup.")
        finally:
            if proc.poll() is None:
                proc.kill()
    for offset in range(0, len(data), SIZE):
        patch = data[offset:offset + SIZE]
        if verified(patch):
            return patch
    raise ValueError("No matching .hcd file on that host. Try a raw backup.")


def local_path(bsp):
    return bsp.parent / "firmware" / DEFAULT.name / NAME


def cached_path(bsp):
    path = local_path(bsp)
    # Preserve imports from the original local-build workflow.
    if not path.exists() and not path.is_symlink():
        path = bsp / "dashie-local/brcm" / NAME
    return path


def load(bsp):
    path = cached_path(bsp)
    if path.is_symlink() or not path.is_file() or path.stat().st_size != SIZE:
        raise ValueError("Missing or invalid Bluetooth patch. Run ./dashie firmware FILE first.")
    data = path.read_bytes()
    if not verified(data):
        raise ValueError("Bluetooth firmware failed verification. Run ./dashie firmware FILE again.")
    return data


def recover(bsp, source, host):
    if host is not None:
        data = from_ssh(host)
    else:
        path = Path(source)
        if not path.is_file():
            raise ValueError("Supply a regular backup file or an extracted .hcd file.")
        with path.open("rb") as stream:
            data = extract(stream)
    dest = local_path(bsp)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / NAME
        with staged.open("xb") as out:
            os.fchmod(out.fileno(), 0o600)
            out.write(data)
        staged.replace(dest)
    print(f"Verified {NAME} ({SIZE} bytes, SHA-256 {SHA256})")
    print(f"Saved locally to {dest}. Keep this file and your backup private.")


def slot(stream, expected=None, board=DEFAULT):
    """Locate only the preallocated patch in the first GPT partition (env)."""
    head = stream.read(4096)
    if len(head) != 4096 or head[512:520] != b"EFI PART" or struct.unpack_from("<Q", head, 584)[0] != 2:
        raise ValueError("Expected a Dashie GPT image.")
    first, last = struct.unpack_from("<QQ", head, 1024 + 32)
    label = head[1080:1152].decode("utf-16le").rstrip("\0")
    if label != "env" or not 8 <= first <= last < 32768:
        raise ValueError("Unexpected Dashie environment partition.")
    stream.seek(first * 512)
    length = (last - first + 1) * 512
    env = stream.read(length)
    payload = board.marker.ljust(board.size, b"\0") if expected is None else expected
    if len(env) != length or env.count(payload) != 1:
        raise ValueError("Missing or ambiguous firmware slot. Rebuild the generic image.")
    pos = env.index(payload)
    # The BSP formats env as FAT12/16. Check its short-name directory
    # entry so a stale marker in unallocated space can never be selected.
    sector, cluster, reserved, copies, entries, _, _, fat = struct.unpack_from("<HBHBHHBH", env, 11)
    root = (reserved + copies * fat) * sector
    end = root + entries * 32
    if sector != 512 or not cluster or not entries or end > len(env):
        raise ValueError("Invalid environment FAT layout.")
    files = [i for i in range(root, end, 32) if env[i:i+11] == b"DASHIE  HCD"]
    if len(files) != 1:
        raise ValueError("Missing or duplicate dashie.hcd.")
    start, size = struct.unpack_from("<HI", env, files[0] + 26)
    data = (end + 511) // 512 * 512
    if start < 2 or size != board.size or data + (start - 2) * cluster * sector != pos:
        raise ValueError("Firmware file does not match its reserved slot.")
    return first * 512 + pos


def personalize(source, dest, patch):
    """Stream a private installer, replacing only the placeholder, never the source."""
    if not verified(patch) or source.resolve() == dest.resolve():
        raise ValueError("Invalid Bluetooth firmware or output path.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        candidate = Path(tmp) / dest.name
        with zipfile.ZipFile(source) as src, zipfile.ZipFile(
                candidate, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as out:
            candidate.chmod(0o600)
            with src.open("superbird.wic") as image:
                offset = slot(image)
            for name in ("meta.json", "superbird-boot.bin", "superbird.wic"):
                with src.open(name) as inp, out.open(name, "w", force_zip64=True) as dst:
                    if name == "superbird.wic":
                        dst.write(inp.read(offset))
                        if inp.read(SIZE) != DEFAULT.marker.ljust(SIZE, b"\0"):
                            raise ValueError("Firmware placeholder changed.")
                        dst.write(patch)
                    shutil.copyfileobj(inp, dst, CHUNK)
        with zipfile.ZipFile(candidate) as check:
            with check.open("superbird.wic") as image:
                if slot(image, patch) != offset:
                    raise ValueError("Incorrect firmware offset.")
            if check.testzip():
                raise ValueError("Private installer failed CRC verification.")
        candidate.replace(dest)

"""Recover the supported Car Thing Bluetooth patch from owner-supplied data."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile

NAME = "BCM20703A2.hcd"
SIZE = 44163
SHA256 = "7867d65f61d212be52d2dd0ccd5e152c48417d3bb2f0f11a93fbcf423b7fa206"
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
    return bsp / "dashie-local/brcm" / NAME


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

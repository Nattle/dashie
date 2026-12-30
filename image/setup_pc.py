"""Preflight from the flashing computer and send an address over USB serial."""
import argparse
import http.client
import os
from pathlib import Path
import select
import sys
import termios
import time
import tty

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "image/meta-dashie/recipes-core/dashie/files"))
from dashboard import DEFAULT_URL, endpoint, select_url

CHECKED = ROOT / ".build/checked-url"


def check(url):
    CHECKED.parent.mkdir(exist_ok=True)
    CHECKED.unlink(missing_ok=True)
    result = select_url(url)
    CHECKED.write_text(result)
    print(f"PC reached {result}")
    if result.startswith("http:"):
        print("HTTP is unencrypted. Use only on a trusted network.")


def exchange(fd, message, expected):
    os.write(fd, b"DASHIE/1 " + message + b"\n")
    deadline = time.monotonic() + 5
    data = b""
    while len(data) < 256:
        if not select.select([fd], [], [], max(0, deadline - time.monotonic()))[0]:
            raise TimeoutError("No Dashie reply. Check the port and open the address screen.")
        chunk = os.read(fd, 256)
        if not chunk:
            raise OSError("USB disconnected")
        data += chunk
        if b"\n" in data:
            if data.strip() == b"DASHIE/1 " + expected:
                return
            break
    raise OSError("Unexpected reply. Confirm the Dashie Setup port and address screen.")


def setup(port):
    if not CHECKED.is_file():
        raise ValueError("Run ./dashie check [URL] first.")
    url = CHECKED.read_text()
    endpoint(url)
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            exchange(fd, b"HELLO", b"READY")
            exchange(fd, b"URL " + url.encode("ascii"), b"DISPLAYED")
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, old)
    finally:
        os.close(fd)
    print(f"Verify {url} on Dashie, then tap Find PAN.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(prog="./dashie")
    commands = parser.add_subparsers(required=True, dest="command")
    commands.add_parser("check").add_argument("url", nargs="?", default=DEFAULT_URL)
    commands.add_parser("setup").add_argument("port")
    args = parser.parse_args()
    try:
        if args.command == "check":
            check(args.url)
        else:
            setup(args.port)
    except (ValueError, OSError, http.client.HTTPException, termios.error) as exc:
        parser.exit(1, f"{args.command} failed: {exc}\n")

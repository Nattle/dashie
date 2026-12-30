"""Dedicated, non-routed PAN on the Home Assistant host."""
import ctypes as c
import fcntl
import ipaddress
import json
from pathlib import Path
import re
import socket
import struct
import subprocess
import time
from urllib.parse import urlsplit

BRIDGE = "dashie-pan"
TABLE = "dashie_pan"
OWNER = "dashie-pan-v1"


class Config:
    def __init__(self, options):
        self.adapter = options["adapter"]
        if not re.fullmatch(r"auto|hci[0-9]+", self.adapter):
            raise ValueError("Use auto or an adapter such as hci0.")
        self.net = ipaddress.IPv4Network(options["subnet"])
        private = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        if self.net.prefixlen != 29 or not any(
                self.net.subnet_of(ipaddress.ip_network(n)) for n in private):
            raise ValueError("Choose an unused private IPv4 /29 subnet.")
        self.ip = str(self.net[1])
        url = options["dashboard_url"]
        if not re.fullmatch(r"[a-zA-Z0-9.:/_-]{1,512}", url):
            raise ValueError("Use a short dashboard URL without credentials or query strings.")
        u = urlsplit(url)
        self.host = u.hostname or ""
        self.port = u.port if u.port is not None else (443 if u.scheme == "https" else 80)
        if (u.scheme not in ("http", "https") or u.netloc.endswith(":")
                or not 1 <= self.port <= 65535 or self.port in (53, 8571)
                or len(self.host) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x)
                                                  for x in self.host.split("."))
                or (re.fullmatch(r"[0-9.]+", self.host) and self.host != self.ip)):
            raise ValueError("Use a local HTTP(S) dashboard hostname or the PAN gateway address.")
        self.url = u.geturl()

    def dns(self):
        args = ["dnsmasq", "--keep-in-foreground", "--conf-file=/dev/null",
                "--bind-interfaces", "--interface=" + BRIDGE, "--except-interface=lo",
                "--no-resolv", "--no-hosts", "--dhcp-leasefile=/run/dashie.leases",
                "--pid-file=/run/dashie.pid", "--dhcp-option=3",
                "--dhcp-option=6," + self.ip, "--dhcp-option=42," + self.ip,
                f"--dhcp-range={self.net[2]},{self.net[6]},255.255.255.248,1h"]
        if self.host != self.ip:
            args.append(f"--host-record={self.host},{self.ip}")
        return args

    def rules(self):
        return f"""
create table bridge {TABLE}
table bridge {TABLE} {{
 set enrolled {{ typeof meta iif . ether saddr; flags timeout; timeout 6s; }}
 chain incoming {{
  type filter hook prerouting priority -300; policy accept;
  meta ibrname "{BRIDGE}" meta iif . ether saddr @enrolled ether type {{ arp, ip }} accept
  meta ibrname "{BRIDGE}" drop
 }}
 chain peers {{
  type filter hook forward priority -300; policy accept;
  meta ibrname "{BRIDGE}" drop
 }}
}}
create table inet {TABLE}
table inet {TABLE} {{
 chain local_in {{
  type filter hook input priority -200; policy accept;
  iifname "{BRIDGE}" jump pan
 }}
 chain pan {{
  udp sport 68 udp dport 67 accept
  ip saddr != {self.net} drop
  ip saddr {self.ip} drop
  ip daddr {self.ip} udp dport {{ 53, 123 }} accept
  ip daddr {self.ip} tcp dport {{ 53, {self.port} }} accept
  ip daddr 224.0.0.251 udp dport 5353 accept
  drop
 }}
 chain transit {{
  type filter hook forward priority -200; policy accept;
  iifname "{BRIDGE}" drop
  oifname "{BRIDGE}" drop
 }}
}}
"""


# Linux BNEPGETCONNLIST. Bind admission to the kernel's peer and interface,
# since BlueZ may also accept connections from other trusted host devices.
class Connection(c.Structure):
    _fields_ = [("flags", c.c_uint32), ("role", c.c_uint16), ("state", c.c_uint16),
                ("dst", c.c_ubyte * 6), ("device", c.c_char * 16)]


class Request(c.Structure):
    _fields_ = [("count", c.c_uint32), ("entries", c.POINTER(Connection))]


def sessions():
    entries = (Connection * 64)()
    req = Request(len(entries), entries)
    with socket.socket(31, socket.SOCK_RAW, 4) as ctl:  # AF_BLUETOOTH, BTPROTO_BNEP
        fcntl.ioctl(ctl, 0x800442D2, req)
    peers = {}
    for row in entries[:req.count]:
        name = row.device.decode("ascii")
        if (Path("/sys/class/net") / name / "master").resolve().name == BRIDGE:
            peers[bytes(row.dst).hex(":").upper()] = socket.if_nametoindex(name)
    return peers


def run(*cmd, data=None):
    return subprocess.run(cmd, input=data, text=True, capture_output=True,
                          timeout=5, check=True).stdout


def nft(data):
    run("nft", "-f", "-", data=data + "\n")


def ntp(query):
    if len(query) != 48 or query[0] & 7 != 3 or (query[0] >> 3) & 7 not in (3, 4):
        return
    now = time.time_ns()
    if now < 1704067200_000000000:
        return
    stamp = struct.pack("!Q", ((now << 32) // 10**9 + (2208988800 << 32)) % 2**64)
    return bytes([(query[0] & 56) | 4, 8, query[2], 236]) + bytes(8) + b"LOCL" + stamp + query[40:] + stamp * 2


def mdns(cfg, query):
    # Accept an A or ANY question, including a combined A/AAAA lookup.
    # Only allow pointers back to the first name. Never follow arbitrary offsets.
    name = b"".join(bytes([len(x)]) + x.encode() for x in cfg.host.split(".")) + b"\0"
    if len(query) < 12 or query[2:4] != bytes(2):
        return
    count = int.from_bytes(query[4:6], "big")
    if count not in (1, 2):
        return
    pos = 12
    unicast = None
    for i in range(count):
        if i and query[pos:pos+2] == b"\xc0\x0c":
            pos += 2
        elif query[pos:pos+len(name)].lower() == name:
            pos += len(name)
        else:
            return
        if pos + 4 > len(query):
            return
        kind, cls = struct.unpack_from("!HH", query, pos)
        if cls & 0x7fff != 1:
            return
        if kind in (1, 255):
            unicast = bool(cls & 0x8000)
        pos += 4
    if unicast is None:
        return
    return unicast, mdns_answer(cfg, name)


def mdns_answer(cfg, name):
    return (bytes(2) + b"\x84\0\0\0\0\1" + bytes(4) + name
            + struct.pack("!HHIH", 1, 1, 30, 4) + socket.inet_aton(cfg.ip))


class Network:
    def __init__(self, cfg):
        self.cfg = cfg
        self.index = None
        self.filtered = False
        self.dns = None
        self.sockets = []
        self.online = set()

    def start(self):
        sessions()
        for route in json.loads(run("ip", "-j", "-4", "route", "show", "table", "all")):
            dst = route.get("dst", "default")
            if dst != "default" and self.cfg.net.overlaps(ipaddress.ip_network(dst, strict=False)):
                raise RuntimeError("PAN subnet overlaps a host route. Choose a different /29.")
        run("ip", "link", "add", BRIDGE, "address", "02:da:51:00:00:01", "type", "bridge")
        self.index = socket.if_nametoindex(BRIDGE)
        run("ip", "link", "set", BRIDGE, "alias", OWNER)
        nft(self.cfg.rules())
        self.filtered = True
        run("ip", "addr", "add", self.cfg.ip + "/29", "dev", BRIDGE)
        run("ip", "link", "set", BRIDGE, "up")
        self.listen(123)
        if self.cfg.host.endswith(".local"):
            self.listen(5353)
        self.dns = subprocess.Popen(self.cfg.dns())

    def listen(self, port):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sockets.append(s)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, BRIDGE.encode() + b"\0")
        if port == 5353:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("224.0.0.251", port))
            addr = socket.inet_aton(self.cfg.ip)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton("224.0.0.251") + addr)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, addr)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
        else:
            s.bind((self.cfg.ip, port))
        s.setblocking(False)

    def respond(self, s):
        try:
            query, peer = s.recvfrom(1500)
            if ipaddress.ip_address(peer[0]) not in self.cfg.net:
                return
            if s.getsockname()[1] == 123:
                answer = ntp(query)
            else:
                response = mdns(self.cfg, query)
                if not response:
                    return
                unicast, answer = response
                if not unicast:
                    peer = ("224.0.0.251", 5353)
            if answer:
                s.sendto(answer, peer)
        except OSError:
            pass  # Link disappeared during reply.

    def refresh(self, allowed):
        if socket.if_nametoindex(BRIDGE) != self.index:
            raise RuntimeError("The PAN bridge was replaced.")
        if self.dns.poll() is not None:
            raise RuntimeError("DHCP/DNS stopped. Check the app log for port conflicts.")
        peers = sessions()
        online = set(peers).intersection(allowed)
        if online or self.online:
            rules = f"flush set bridge {TABLE} enrolled\n"
            if online:
                values = ", ".join(f"{peers[a]} . {a}" for a in online)
                rules += f"add element bridge {TABLE} enrolled {{ {values} }}"
            nft(rules)
        self.online = online

    def close(self):
        if self.dns and self.dns.poll() is None:
            self.dns.terminate()
            try:
                self.dns.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.dns.kill()
                self.dns.wait()
        for s in self.sockets:
            s.close()
        if self.index and (self.index, BRIDGE) in socket.if_nameindex():
            run("ip", "link", "del", BRIDGE, "type", "bridge")
        if self.filtered:
            nft(f"delete table bridge {TABLE}\ndelete table inet {TABLE}")

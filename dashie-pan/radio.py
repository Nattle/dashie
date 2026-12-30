"""BlueZ NAP registration and short-lived numeric comparison agent."""
import json
from pathlib import Path
import re
import secrets
import time

import dbus
import dbus.service

from network import BRIDGE

BLUEZ = "org.bluez"
ADAPTER = BLUEZ + ".Adapter1"
SERVER = BLUEZ + ".NetworkServer1"
DEVICE = BLUEZ + ".Device1"
AGENT = BLUEZ + ".Agent1"
MANAGER = BLUEZ + ".AgentManager1"
PATH = dbus.ObjectPath("/org/dashie/Pair")
PAN_UUIDS = {"0000" + short + "-0000-1000-8000-00805f9b34fb" for short in ("000f", "1116")}


class Rejected(dbus.DBusException):
    _dbus_error_name = "org.bluez.Error.Rejected"


def choose(objects, adapter):
    candidates = [str(p) for p, obj in objects.items() if ADAPTER in obj
                  and (adapter == "auto" or p == "/org/bluez/" + adapter)]
    if not candidates:
        raise RuntimeError("No local Bluetooth adapter. Attach a Classic radio to Home Assistant.")
    if len(candidates) != 1:
        raise RuntimeError("Select an adapter in Configuration. Found " +
                           ", ".join(p.split("/")[-1] for p in candidates))
    path = candidates[0]
    if not objects[path][ADAPTER]["Powered"]:
        raise RuntimeError("Turn on the Bluetooth adapter in Home Assistant.")
    if SERVER not in objects[path]:
        raise RuntimeError("BlueZ NetworkServer1 unavailable. Check Classic Bluetooth and BNEP support.")
    return path


class Agent(dbus.service.Object):
    def __init__(self, radio):
        super().__init__(radio.bus, PATH)
        self.radio = radio

    def check(self, sender):
        if sender != self.radio.owner:
            raise Rejected()

    @dbus.service.method(AGENT, in_signature="ou", out_signature="", sender_keyword="sender",
                         async_callbacks=("reply", "error"))
    def RequestConfirmation(self, device, passkey, reply, error, sender=None):
        self.check(sender)
        self.radio.prompt(str(device), int(passkey), reply, error)

    @dbus.service.method(AGENT, in_signature="os", out_signature="", sender_keyword="sender")
    def AuthorizeService(self, device, uuid, sender=None):
        self.check(sender)
        r = self.radio
        if uuid.lower() not in PAN_UUIDS or (device != r.accepted and device not in r.paths()):
            raise Rejected()

    @dbus.service.method(AGENT, in_signature="", out_signature="", sender_keyword="sender")
    def Cancel(self, sender=None):
        self.check(sender)
        self.radio.pending = None

    @dbus.service.method(AGENT, in_signature="", out_signature="", sender_keyword="sender")
    def Release(self, sender=None):
        self.check(sender)
        self.radio.registered = False
        self.radio.deadline = 0


class Radio:
    def __init__(self, cfg, storage=Path("/data/peers.json")):
        self.cfg = cfg
        self.storage = storage
        self.records = json.loads(storage.read_text()) if storage.exists() else {}
        self.bus = dbus.SystemBus(private=True)
        self.registered = self.nap = False
        self.pending = self.accepted = None
        self.deadline = 0
        self.restore = {}
        self.message = ""

    def iface(self, path, name):
        return dbus.Interface(self.bus.get_object(self.owner, path, introspect=False), name)

    def objects(self):
        return self.iface("/", "org.freedesktop.DBus.ObjectManager").GetManagedObjects(timeout=5)

    def prepare(self):
        self.owner = self.bus.get_name_owner(BLUEZ)
        objs = self.objects()
        self.path = choose(objs, self.cfg.adapter)
        props = objs[self.path][ADAPTER]
        self.address = str(props["Address"])
        self.name = str(props["Alias"])
        self.agent = Agent(self)
        self.lost = False
        self.next_check = 0
        self.allowed = set()
        self.bus.add_signal_receiver(self.removed, "InterfacesRemoved",
                                     "org.freedesktop.DBus.ObjectManager", self.owner, "/")
        self.manager = self.iface("/org/bluez", MANAGER)
        self.props = self.iface(self.path, dbus.PROPERTIES_IFACE)
        self.server = self.iface(self.path, SERVER)

    def removed(self, path, interfaces):
        if path == self.path and SERVER in interfaces:
            self.lost = True

    def start(self):
        self.server.Register("nap", BRIDGE, timeout=5)
        self.nap = True

    def paths(self):
        return {self.path + "/dev_" + a.replace(":", "_"): a
                for a in self.records.get(self.address, [])}

    def save(self, peers):
        records = {**self.records, self.address: sorted(peers)}
        tmp = self.storage.with_suffix(".tmp")
        tmp.write_text(json.dumps(records))
        tmp.replace(self.storage)
        self.records = records
        self.next_check = 0

    def begin(self):
        if self.deadline:
            raise ValueError("Pairing is already open.")
        before = self.props.GetAll(ADAPTER)
        self.deadline = time.monotonic() + 90
        self.message = ""
        try:
            self.manager.RegisterAgent(PATH, "DisplayYesNo")
            self.registered = True
            self.manager.RequestDefaultAgent(PATH)
            for key in ("Pairable", "Discoverable"):
                if not before[key]:
                    self.restore[key] = dbus.Boolean(False, variant_level=1)
                    self.props.Set(ADAPTER, key, dbus.Boolean(True, variant_level=1))
        except Exception:
            self.finish()
            raise

    def prompt(self, path, code, reply, error):
        if (time.monotonic() >= self.deadline or self.pending or self.accepted
                or not re.fullmatch(self.path + r"/dev_[0-9A-F]{2}(?:_[0-9A-F]{2}){5}", path)
                or not 0 <= code <= 999999):
            return error(Rejected())
        if self.iface(path, dbus.PROPERTIES_IFACE).Get(DEVICE, "Paired"):
            return error(Rejected())
        self.pending = (path, f"{code:06d}", secrets.token_hex(16), reply, error)

    def action(self, command, key):
        if command == "pair":
            return self.begin()
        if command == "cancel":
            return self.finish()
        if command == "forget":
            path = next((p for p, addr in self.paths().items() if addr == key), None)
            if not path:
                raise ValueError("Unknown pairing.")
            if path in self.objects():
                self.iface(self.path, ADAPTER).RemoveDevice(dbus.ObjectPath(path))
            self.save(set(self.paths().values()) - {key})
            self.message = "Removed pairing. Reset the pairing on Dashie before pairing again."
            return
        if (command not in ("approve", "reject") or not self.pending
                or key != self.pending[2] or time.monotonic() >= self.deadline):
            raise ValueError("Pairing request expired.")
        if command == "reject":
            return self.finish()
        self.accepted, _, _, reply, _ = self.pending
        self.pending = None
        self.deadline = min(self.deadline, time.monotonic() + 30)
        reply()

    def finish(self):
        self.deadline = 0
        self.accepted = None
        if self.pending:
            self.pending[-1](Rejected())
            self.pending = None
        try:
            for key in reversed(list(self.restore)):
                self.props.Set(ADAPTER, key, self.restore[key], timeout=5)
                del self.restore[key]
        finally:
            if self.registered:
                self.manager.UnregisterAgent(PATH, timeout=5)
                self.registered = False

    def tick(self):
        # Avoid polling all host Bluetooth objects each second outside pairing.
        if not self.lost and not self.deadline and not self.restore and time.monotonic() < self.next_check:
            return self.allowed
        if self.lost or self.bus.get_name_owner(BLUEZ) != self.owner:
            raise RuntimeError("BlueZ restarted.")
        if (self.registered or self.restore or self.deadline) and time.monotonic() >= self.deadline:
            self.finish()
            self.message = "Pairing closed. Start again if the device did not connect."
        objs = self.objects()
        if (choose(objs, self.cfg.adapter) != self.path
                or objs[self.path][ADAPTER]["Address"] != self.address):
            raise RuntimeError("Adapter changed.")
        if self.accepted:
            props = objs.get(self.accepted, {}).get(DEVICE, {})
            if props.get("Paired"):
                addr = str(props["Address"])
                if self.accepted != self.path + "/dev_" + addr.replace(":", "_"):
                    raise RuntimeError("Unexpected Bluetooth address.")
                self.save(set(self.paths().values()) | {addr})
                self.iface(self.accepted, dbus.PROPERTIES_IFACE).Set(
                    DEVICE, "Trusted", dbus.Boolean(True, variant_level=1))
                self.finish()
                self.message = "Paired. Continue on Dashie."
        self.allowed = {addr for p, addr in self.paths().items()
                        if objs.get(p, {}).get(DEVICE, {}).get("Paired")}
        self.next_check = time.monotonic() + 10
        return self.allowed

    def state(self, online):
        return dict(name=self.name, address=self.address, message=self.message,
                    seconds=max(0, int(self.deadline - time.monotonic() + 0.99)),
                    waiting=bool(self.accepted),
                    prompt=self.pending[:3] if self.pending else None,
                    peers=[dict(address=a, online=a in online) for a in self.paths().values()])

    def close(self):
        try:
            self.finish()
            if self.nap:
                self.server.Unregister("nap", timeout=5)
        finally:
            self.bus.close()

"""Run under dbus-run-session. Simulate both BlueZ and the incoming pairing."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashie-pan"))
import radio
import network

HOST = "/org/bluez/hci0"
PEER = HOST + "/dev_02_00_00_00_00_01"
ADDR = "02:00:00:00:00:01"
PROPS = dbus.PROPERTIES_IFACE


class FakeBlueZ(dbus.service.Object):
    SUPPORTS_MULTIPLE_OBJECT_PATHS = True

    def __init__(self, bus):
        super().__init__(bus, "/")
        for path in (HOST, PEER, "/org/bluez"):
            self.add_to_connection(bus, path)
        self.adapter = dict(Address="02:00:00:00:00:02", Powered=True, Alias="Host",
                            Pairable=False, Discoverable=False)
        self.device = dict(Address=ADDR, Paired=False, Trusted=False)

    @dbus.service.method("org.freedesktop.DBus.ObjectManager", "", "a{oa{sa{sv}}}")
    def GetManagedObjects(self):
        return {HOST: {radio.ADAPTER: self.adapter, radio.SERVER: {}},
                PEER: {radio.DEVICE: self.device}}

    @dbus.service.method(PROPS, "s", "a{sv}")
    def GetAll(self, iface):
        return self.adapter if iface == radio.ADAPTER else self.device

    @dbus.service.method(PROPS, "ss", "v")
    def Get(self, iface, prop):
        return self.GetAll(iface)[prop]

    @dbus.service.method(PROPS, "ssv", "")
    def Set(self, iface, prop, value):
        self.GetAll(iface)[prop] = value

    @dbus.service.method(radio.SERVER, "ss", "")
    def Register(self, uuid, bridge):
        assert uuid == "nap" and bridge == network.BRIDGE

    @dbus.service.method(radio.SERVER, "s", "")
    def Unregister(self, uuid):
        assert uuid == "nap"

    @dbus.service.method(radio.MANAGER, "o", "")
    def UnregisterAgent(self, path):
        assert path == radio.PATH

    @dbus.service.method(radio.MANAGER, "os", "")
    def RegisterAgent(self, path, capability):
        assert capability == "DisplayYesNo"

    @dbus.service.method(radio.MANAGER, "o", "", sender_keyword="sender")
    def RequestDefaultAgent(self, path, sender=None):
        proxy = self.connection.get_object(sender, path, introspect=False)
        dbus.Interface(proxy, radio.AGENT).RequestConfirmation(
            dbus.ObjectPath(PEER), dbus.UInt32(25),
            reply_handler=lambda: self.device.update(Paired=True), error_handler=print)


def client(bus):
    deadline = time.monotonic() + 6

    def wait(condition):
        while not condition():
            if time.monotonic() > deadline:
                raise TimeoutError("Pairing simulation timed out")
            GLib.MainContext.default().iteration(False)
            time.sleep(0.01)

    wait(lambda: bus.name_has_owner(radio.BLUEZ))
    with tempfile.TemporaryDirectory() as tmp:
        cfg = network.Config(dict(adapter="auto", dashboard_url="http://homeassistant.local:8123",
                                  subnet="10.77.0.0/29"))
        r = radio.Radio(cfg, Path(tmp) / "peers.json")
        try:
            r.prepare()
            r.start()
            r.begin()
            wait(lambda: r.pending)
            assert r.pending[1] == "000025"
            r.action("approve", r.pending[2])
            wait(lambda: ADDR in r.tick())
            assert r.iface(PEER, PROPS).Get(radio.DEVICE, "Trusted")
            assert not r.props.Get(radio.ADAPTER, "Discoverable")
            assert not r.props.Get(radio.ADAPTER, "Pairable")
            print("D-Bus pairing simulation passed.")
        finally:
            r.close()


if __name__ == "__main__":
    os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = os.environ["DBUS_SESSION_BUS_ADDRESS"]
    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    if sys.argv[1:]:
        service = FakeBlueZ(bus)
        name = dbus.service.BusName(radio.BLUEZ, bus=bus, do_not_queue=True)
        GLib.MainLoop().run()
    else:
        with subprocess.Popen([sys.executable, "-B", __file__, "fake"]) as proc:
            try:
                client(bus)
            finally:
                proc.terminate()

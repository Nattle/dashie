#!/usr/bin/python3
"""Own the BlueZ connection for the lifetime of the kiosk."""
import http.client
import json
from pathlib import Path
import re
import os
import tty
import termios
import subprocess
import threading
import sys
from dashboard import DEFAULT_URL, endpoint, select_url

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk

BLUEZ = "org.bluez"
ADAPTER = "/org/bluez/hci0"
DEVICE = BLUEZ + ".Device1"
NETWORK = BLUEZ + ".Network1"
AGENT = BLUEZ + ".Agent1"
CONFIG = Path.home() / "dashboard.json"


def device_path(address):
    if not re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", address):
        raise ValueError("Invalid Bluetooth address")
    return ADAPTER + "/dev_" + address.replace(":", "_")


class Rejected(dbus.DBusException):
    _dbus_error_name = BLUEZ + ".Error.Rejected"


class Pairing(dbus.service.Object):
    path = "/dashie/agent"

    def __init__(self, app):
        super().__init__(app.bus, self.path)
        self.app = app
        self.pending = None

    @dbus.service.method(AGENT, in_signature="ou", out_signature="",
                         async_callbacks=("ok", "fail"))
    def RequestConfirmation(self, device, code, ok, fail):
        if device != self.app.peer or self.pending or self.app.state != "pair":
            fail(Rejected())
            return
        self.pending = ok, fail
        self.app.page(f"Compare {code:06d} with the code on {self.app.address}")
        self.app.button("Codes match", lambda: self.answer(True))
        self.app.button("Reject", lambda: self.answer(False))

    def answer(self, accepted):
        if self.pending:
            ok, fail = self.pending
            self.pending = None
            self.app.page("Waiting for pairing…")
            ok() if accepted else fail(Rejected())

    @dbus.service.method(AGENT, in_signature="", out_signature="")
    def Cancel(self):
        self.pending = None

    @dbus.service.method(AGENT, in_signature="", out_signature="")
    def Release(self):
        Gtk.main_quit()


class Dashie:
    def __init__(self, bus):
        self.bus = bus
        self.agent = Pairing(self)
        self.interface("/org/bluez", BLUEZ + ".AgentManager1").RegisterAgent(
            self.agent.path, "DisplayYesNo")
        self.adapter = self.interface(ADAPTER, BLUEZ + ".Adapter1")
        self.interface(ADAPTER, dbus.PROPERTIES_IFACE).Set(
            BLUEZ + ".Adapter1", "Powered", dbus.Boolean(True))
        self.window = Gtk.Window()
        self.window.fullscreen()
        self.browser = None
        self.state = "start"
        self.peer = None
        self.url = DEFAULT_URL
        self.usb_fd = None
        self.page("Dashie")
        try:
            saved = json.loads(CONFIG.read_text())
            endpoint(saved["url"])
            self.peer = device_path(saved["address"])
            self.address, self.url = saved["address"], saved["url"]
        except (OSError, ValueError, TypeError, KeyError):
            self.edit()
            GLib.timeout_add(250, self.receive_setup)
        else:
            self.page("Opening " + self.url)
            self.button("Change settings", self.edit)
            GLib.timeout_add_seconds(6, self.resume)

    def receive_setup(self):
        if self.browser or CONFIG.exists():
            if self.usb_fd is not None:
                os.close(self.usb_fd)
                self.usb_fd = None
            return False
        try:
            if self.usb_fd is None:
                self.usb_fd = os.open("/dev/ttyGS0", os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY)
                tty.setraw(self.usb_fd, termios.TCSANOW)
                self.buffer = b""
            chunk = os.read(self.usb_fd, 1024)
            if not chunk:
                raise OSError("USB disconnected")
            self.buffer += chunk
            while b"\n" in self.buffer:
                line, self.buffer = self.buffer.split(b"\n", 1)
                os.write(self.usb_fd, self.setup_reply(line) + b"\n")
            if len(self.buffer) > 600:
                self.buffer = b""
        except BlockingIOError:
            pass
        except OSError:
            if self.usb_fd is not None:
                os.close(self.usb_fd)
                self.usb_fd = None
        return True

    def setup_reply(self, line):
        if self.state != "edit":
            return b"DASHIE/1 BUSY"
        if line == b"DASHIE/1 HELLO":
            return b"DASHIE/1 READY"
        if line.startswith(b"DASHIE/1 URL "):
            try:
                url = line.split(b" ", 2)[2].decode("ascii")
                endpoint(url)
            except ValueError:
                return b"DASHIE/1 INVALID"
            # Never start pairing or navigation from USB input.
            self.url = url
            self.edit()
            self.box.get_children()[0].set_text("Check the address from USB before tapping Find PAN")
            return b"DASHIE/1 DISPLAYED"
        return b"DASHIE/1 INVALID"

    def interface(self, path, name):
        return dbus.Interface(self.bus.get_object(BLUEZ, path), name)

    def page(self, title):
        if self.window.get_child():
            self.window.get_child().destroy()
        self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.box.set_border_width(12)
        label = Gtk.Label(label=title)
        label.set_line_wrap(True)
        label.set_max_width_chars(72)
        self.box.pack_start(label, False, False, 5)
        self.window.add(self.box)
        self.window.show_all()

    def button(self, name, action, parent=None):
        button = Gtk.Button(label=name)
        button.set_size_request(-1, 45)
        button.connect("clicked", lambda _: action())
        (parent or self.box).pack_start(button, True, True, 0)
        button.show()

    def edit(self):
        self.state = "edit"
        self.page("Home Assistant • Use HTTP only on a trusted network")
        entry = Gtk.Entry()
        entry.set_text(self.url)
        entry.set_position(-1)
        self.box.pack_start(entry, False, False, 0)
        rows = []

        def keys(upper=False):
            for row in rows:
                row.destroy()
            rows.clear()
            for chars in ("1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm", ".:/-_"):
                row = Gtk.Box(homogeneous=True)
                rows.append(row)
                self.box.pack_start(row, True, True, 0)
                for char in chars.upper() if upper else chars:
                    self.button(char, lambda c=char: entry.set_text(entry.get_text() + c), row)
            row.set_homogeneous(False)
            self.button("Aa", lambda: keys(not upper), row)
            self.button("Clear", lambda: entry.set_text(""), row)
            self.button("Delete", lambda: entry.set_text(entry.get_text()[:-1]), row)
            self.button("Find PAN", submit, row)
            self.window.show_all()

        def submit():
            try:
                endpoint(entry.get_text())
            except ValueError as exc:
                self.box.get_children()[0].set_text(str(exc))
                return
            self.url = entry.get_text()
            self.scan()

        keys()

    def scan(self):
        self.state = "scan"
        self.page("Searching for Bluetooth Classic devices… Make your PAN access point discoverable.")
        try:
            self.adapter.SetDiscoveryFilter({"Transport": "bredr"})
            self.adapter.StartDiscovery()
        except dbus.DBusException as err:
            self.failed("Search failed", err)
            return
        GLib.timeout_add_seconds(10, self.results)

    def results(self):
        try:
            self.adapter.StopDiscovery()
        except dbus.DBusException as err:
            self.failed("Search interrupted", err)
            return
        self.page("Choose the Bluetooth access point providing your Home Assistant network")
        self.button("Search again", self.scan)
        self.button("Edit address", self.edit)
        scroll = Gtk.ScrolledWindow()
        listing = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        scroll.add(listing)
        self.box.pack_start(scroll, True, True, 0)
        objects = self.interface("/", "org.freedesktop.DBus.ObjectManager").GetManagedObjects()
        for path, interfaces in objects.items():
            props = interfaces.get(DEVICE)
            if props and props["Adapter"] == ADAPTER and props["AddressType"] == "public":
                addr = str(props["Address"])
                self.button(f"{props['Alias'][:32]}   {addr}",
                            lambda a=addr: self.select(a), listing)
        self.window.show_all()

    def select(self, address):
        self.address = address
        self.peer = device_path(address)
        self.state = "pair"
        self.page("Pairing with " + address)
        try:
            paired = self.interface(self.peer, dbus.PROPERTIES_IFACE).Get(DEVICE, "Paired")
        except dbus.DBusException as err:
            self.failed("Device disappeared", err)
            return
        if paired:
            self.join()
        else:
            self.interface(self.peer, DEVICE).Pair(reply_handler=self.join,
                error_handler=lambda err: self.failed("Pairing failed", err), timeout=90)

    def resume(self):
        if self.state == "start":
            self.join()

    def join(self):
        self.state = "join"
        self.page("Connecting to PAN on " + self.address)
        try:
            self.interface(self.peer, NETWORK).Connect("nap", reply_handler=self.connected,
                error_handler=lambda err: self.failed("PAN unavailable", err), timeout=45)
        except dbus.DBusException as err:
            self.failed("PAN unavailable", err)

    def failed(self, message, err):
        self.agent.pending = None
        retry = self.state == "join"
        self.state = "retry" if retry else "failed"
        self.page(message + " • " + err.get_dbus_name() + (" • Retrying in 15 seconds" if retry else ""))
        self.button("Change settings", self.edit)
        if retry:
            GLib.timeout_add_seconds(15, self.retry)

    def retry(self):
        if self.state == "retry":
            self.join()

    def connected(self, interface):
        if not re.fullmatch(r"bnep[0-9]+", interface):
            raise RuntimeError("Unexpected PAN interface")
        self.session = object()
        self.checking = False
        self.state = "online"
        self.page("PAN connected. Looking for Home Assistant…")
        self.button("Disconnect and edit settings", self.disconnect)
        self.monitor = GLib.timeout_add_seconds(3, self.check)

    def disconnect(self):
        self.state = "edit"
        if getattr(self, "monitor", None):
            GLib.source_remove(self.monitor)
        self.interface(self.peer, NETWORK).Disconnect()
        self.edit()

    def check(self):
        if self.state != "online":
            return False
        try:
            if not self.interface(self.peer, dbus.PROPERTIES_IFACE).Get(NETWORK, "Connected"):
                Gtk.main_quit()
                return False
        except dbus.DBusException:
            Gtk.main_quit()
            return False
        if self.browser:
            if self.browser.poll() is not None:
                Gtk.main_quit()
        elif not getattr(self, "checking", False):
            self.checking = True
            threading.Thread(target=self.probe, args=(self.session, self.url), daemon=True).start()
        return True

    def probe(self, session, url):
        try:
            selected = select_url(url)
        except (OSError, http.client.HTTPException) as err:
            GLib.idle_add(self.ready, session, url, type(err).__name__)
        else:
            GLib.idle_add(self.ready, session, url, None, selected)

    def ready(self, session, url, error, selected=None):
        # A probe can finish after the user has changed PANs at the same URL.
        if self.state != "online" or session is not self.session or url != self.url:
            return
        self.checking = False
        if error:
            self.box.get_children()[0].set_text(f"Waiting for {url} • {error} • Retrying")
            return
        self.url = url = selected or url
        tmp = CONFIG.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(address=self.address, url=url)))
        tmp.replace(CONFIG)
        self.browser = subprocess.Popen([
            "./chromium-bin", "--ozone-platform=wayland", "--use-angle=gles",
            "--cast-graphics-width=800", "--cast-graphics-height=480",
            "--enable-input", "--enable-wayland-ime", "--wayland-text-input-version=1",
            "--disable-audio-output", url], cwd="/usr/lib/chromium")
        self.window.hide()


if __name__ == "__main__":
    # GTK otherwise logs callback exceptions and leaves a frozen setup screen.
    def restart(kind, error, traceback):
        sys.__excepthook__(kind, error, traceback)
        if Gtk.main_level():
            Gtk.main_quit()

    sys.excepthook = restart
    DBusGMainLoop(set_as_default=True)
    app = Dashie(dbus.SystemBus())
    Gtk.main()

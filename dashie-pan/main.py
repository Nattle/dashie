"""Ingress runs on a worker thread. Only the GLib thread touches BlueZ."""
from concurrent.futures import Future
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import threading
import time

import dbus
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

from network import Config, Network
from radio import Radio

TOKEN = secrets.token_hex(32)
PAGE = Path(__file__).with_name("index.html").read_bytes()
ICON = Path(__file__).with_name("icon.png").read_bytes()


def describe(exc):
    if isinstance(exc, dbus.DBusException):
        return "Bluetooth service error: " + str(exc.get_dbus_name())
    if isinstance(exc, subprocess.CalledProcessError):
        return exc.cmd[0] + " failed. " + exc.stderr.strip()[:250]
    if isinstance(exc, (OSError, RuntimeError, ValueError)):
        return str(exc)
    return type(exc).__name__


class App:
    def __init__(self):
        self.radio = self.net = None
        self.watches = []
        self.error = "Checking Bluetooth and networking…"
        self.retry = 0

    def close(self):
        for watch in self.watches:
            GLib.source_remove(watch)
        self.watches.clear()
        for resource in (self.radio, self.net):
            if resource:
                try:
                    resource.close()
                except Exception as exc:
                    print("Cleanup failed:", describe(exc))
        self.radio = self.net = None

    def tick(self):
        if time.monotonic() < self.retry:
            return True
        try:
            if self.radio is None:
                cfg = Config(json.loads(Path("/data/options.json").read_text()))
                self.radio = Radio(cfg)
                self.radio.prepare()
                self.net = Network(cfg)
                self.net.start()
                for sock in self.net.sockets:
                    self.watches.append(GLib.io_add_watch(sock.fileno(), GLib.PRIORITY_DEFAULT,
                                                         GLib.IO_IN, self.receive, sock))
                self.radio.start()
                self.error = ""
            self.net.refresh(self.radio.tick())
        except Exception as exc:
            reason = describe(exc)
            if reason != self.error:
                print(reason)
            self.error = reason
            self.close()
            self.retry = time.monotonic() + 15
        return True

    def receive(self, fd, condition, sock):
        self.net.respond(sock)
        return True

    def handle(self, future, command, key):
        if not future.set_running_or_notify_cancel():
            return False
        try:
            if self.error:
                future.set_result(dict(error=self.error))
            else:
                if command:
                    self.radio.action(command, key)
                    self.tick()
                if self.error:
                    future.set_result(dict(error=self.error))
                else:
                    future.set_result(dict(url=self.net.cfg.url, **self.radio.state(self.net.online)))
        except Exception as exc:
            future.set_result(dict(alert=describe(exc)))
        return False


class Ingress(ThreadingHTTPServer):
    def verify_request(self, request, address):
        request.settimeout(10)
        return address[0] == "172.30.32.2"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, content, mime):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(content)

    def dispatch(self, command="", key=""):
        result = Future()
        GLib.idle_add(self.server.app.handle, result, command, key)
        try:
            state = result.result(10)
        except TimeoutError:
            result.cancel()
            return self.send_error(503)
        self.send(json.dumps(dict(token=TOKEN, **state)).encode(), "application/json")

    def do_GET(self):
        if self.path.split("?")[0] == "/":
            self.send(PAGE, "text/html; charset=utf-8")
        elif self.path == "/icon.png":
            self.send(ICON, "image/png")
        elif self.path == "/state":
            self.dispatch()
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path != "/action" or self.headers.get("X-Dashie") != TOKEN:
            return self.send_error(403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 512:
                raise ValueError()
            data = json.loads(self.rfile.read(length))
            command, key = data["command"], data.get("key", "")
            if not isinstance(command, str) or not isinstance(key, str):
                raise ValueError()
        except (ValueError, KeyError, TypeError):
            return self.send_error(400)
        self.dispatch(command, key)


def main():
    os.umask(0o077)
    DBusGMainLoop(set_as_default=True)
    loop = GLib.MainLoop()
    app = App()
    with Ingress(("172.30.32.1", 8571), Handler) as server:
        server.app = app
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for sig in (signal.SIGTERM, signal.SIGINT):
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, loop.quit)
        GLib.timeout_add_seconds(1, app.tick)
        try:
            loop.run()
        finally:
            app.close()
            server.shutdown()


if __name__ == "__main__":
    main()

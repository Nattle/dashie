import os
import sys
import tty
import time
from concurrent.futures import ThreadPoolExecutor
import tempfile
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "meta-dashie/recipes-core/dashie/files"))
import dashie as d
import dashboard
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import setup_pc as pc

ADDRESS = "01:23:45:67:89:AB"
URL = "https://ha.example:8123/lovelace/main"


class Setup(TestCase):
    def test_address(self):
        self.assertEqual(d.endpoint(URL), ("ha.example", 8123))
        self.assertEqual(d.endpoint("https://ha.local"), ("ha.local", 443))
        for bad in ["", "http://", "https://", "https://user:pass@ha",
                    "https://ha?token=x", "https://ha:0", "https://ha:70000",
                    "http://ha..local", "http://ha-.local", "http://" + "a"*64,
                    "https://ha\n", "file:///x", "https://ha/ --extra"]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                d.endpoint(bad)

    def test_pairing_only_selected_peer(self):
        agent = d.Pairing.__new__(d.Pairing)
        agent.app = mock.Mock(peer=d.device_path(ADDRESS), state="pair", address=ADDRESS)
        agent.pending = None
        ok, fail = mock.Mock(), mock.Mock()
        agent.RequestConfirmation("/other", 123, ok, fail)
        fail.assert_called_once()
        agent.RequestConfirmation(agent.app.peer, 123, ok, fail)
        ok.assert_not_called()
        agent.app.page.assert_called_once_with("Compare 000123 with the code on " + ADDRESS)
        agent.answer(True)
        ok.assert_called_once()

    def test_session(self):
        app = d.Dashie.__new__(d.Dashie)
        app.interface = mock.Mock()
        net = app.interface.return_value
        app.peer = d.device_path(ADDRESS)
        app.address, app.url = ADDRESS, URL
        app.page = app.button = mock.Mock()
        app.box = mock.MagicMock()
        app.window, app.browser = mock.Mock(), None
        app.join()
        app.interface.assert_called_with(app.peer, d.NETWORK)
        self.assertEqual(net.Connect.call_args.args, ("nap",))
        net.Connect.call_args.kwargs["reply_handler"]("bnep0")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                d, "CONFIG", Path(tmp) / "dashboard.json"), mock.patch.object(
                d.subprocess, "Popen") as launch:
            app.checking = True
            app.ready(object(), URL, None)
            launch.assert_not_called()
            self.assertTrue(app.checking)
            app.ready(app.session, URL, "SSLError")
            launch.assert_not_called()
            self.assertFalse(d.CONFIG.exists())
            app.ready(app.session, URL, None)
            self.assertEqual(d.json.loads(d.CONFIG.read_text()), dict(address=ADDRESS, url=URL))
            args = launch.call_args.args[0]
            self.assertEqual(args[-1], URL)
            self.assertNotIn("--no-sandbox", args)
            net.Get.return_value = False
            with mock.patch.object(d.Gtk, "main_quit") as quit_app:
                app.check()
                quit_app.assert_called_once()

    def test_screen(self):
        if not d.Gtk.init_check()[0]:
            self.skipTest("needs a display")
        app = d.Dashie.__new__(d.Dashie)
        app.window = d.Gtk.Window()
        app.url = d.DEFAULT_URL
        app.scan = mock.Mock()
        app.edit()
        self.addCleanup(app.window.destroy)

        def tap(label):
            for row in app.box.get_children()[2:]:
                for btn in row.get_children():
                    if btn.get_label() == label:
                        btn.clicked()
                        return
            self.fail(label)

        tap("Find PAN")
        app.scan.assert_called_once()
        self.assertEqual(app.url, "http://homeassistant.local:8123")
        app.scan.reset_mock()
        tap("Clear")
        tap("Find PAN")
        app.scan.assert_not_called()
        for char in "https://ha.local:8123":
            tap(char)
        tap("Find PAN")
        app.scan.assert_called_once()
        self.assertEqual(app.url, "https://ha.local:8123")
        width, height = app.box.get_preferred_size()[0].width, app.box.get_preferred_size()[0].height
        self.assertLessEqual(width, 800)
        self.assertLessEqual(height, 480)

    def test_retry_and_cancel(self):
        app = d.Dashie.__new__(d.Dashie)
        app.state = "join"
        app.page, app.button, app.agent = mock.Mock(), mock.Mock(), mock.Mock()
        err = mock.Mock()
        err.get_dbus_name.return_value = "org.bluez.Error.Failed"
        with mock.patch.object(d.GLib, "timeout_add_seconds") as timer:
            app.failed("PAN unavailable", err)
        self.assertEqual(app.state, "retry")
        self.assertEqual(timer.call_args.args[0], 15)
        app.join = mock.Mock()
        timer.call_args.args[1]()
        app.join.assert_called_once()
        app.state = "edit"
        timer.call_args.args[1]()
        app.join.assert_called_once()

    def test_tls_preflight(self):
        with mock.patch.object(dashboard.http.client, "HTTPSConnection") as connect, mock.patch.object(
                dashboard.ssl, "create_default_context") as context:
            conn = connect.return_value
            conn.getresponse.return_value.__enter__.return_value.status = 200
            dashboard.reachable(URL)
            connect.assert_called_once_with("ha.example", 8123, timeout=6, context=context.return_value)
            conn.request.assert_called_once_with("GET", "/lovelace/main")

    def test_local_discovery(self):
        first, second = dashboard.DEFAULT_URL, dashboard.FALLBACK_URL
        self.assertEqual(d.endpoint(first), ("homeassistant.local", 8123))
        self.assertEqual(d.endpoint(second), ("homeassistant.local", 80))
        with mock.patch.object(dashboard, "reachable", side_effect=[None, OSError(), None]) as probe:
            self.assertEqual(dashboard.select_url(first), first)
            self.assertEqual(dashboard.select_url(first), second)
            self.assertEqual(probe.call_args_list, [mock.call(first), mock.call(first), mock.call(second)])

    def test_failed_check_clears_old_address_and_never_downgrades(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                pc, "CHECKED", Path(tmp) / "checked"), mock.patch.object(
                dashboard, "reachable", side_effect=OSError()) as probe:
            pc.CHECKED.write_text(d.DEFAULT_URL)
            with self.assertRaises(OSError):
                pc.check(URL)
            self.assertFalse(pc.CHECKED.exists())
            probe.assert_called_once_with(URL)

    def test_usb_setup(self):
        app = d.Dashie.__new__(d.Dashie)
        app.state, app.browser = "edit", None
        app.box, app.edit, app.scan = mock.MagicMock(), mock.Mock(), mock.Mock()
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        tty.setraw(slave)
        os.set_blocking(master, False)
        app.usb_fd, app.buffer = master, b""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                pc, "CHECKED", Path(tmp) / "checked"), mock.patch.object(
                d, "CONFIG", Path(tmp) / "dashboard"), ThreadPoolExecutor(1) as pool:
            pc.CHECKED.write_text(URL)
            sent = pool.submit(pc.setup, os.ttyname(slave))
            deadline = time.monotonic() + 3
            while not sent.done() and time.monotonic() < deadline:
                app.receive_setup()
                time.sleep(.01)
            sent.result(timeout=1)
            self.assertEqual(app.url, URL)
            app.edit.assert_called_once()
            app.scan.assert_not_called()
            self.assertFalse(d.CONFIG.exists())
            self.assertEqual(app.setup_reply(b"DASHIE/1 URL file:///etc"), b"DASHIE/1 INVALID")
            app.state = "pair"
            self.assertEqual(app.setup_reply(b"DASHIE/1 URL http://other"), b"DASHIE/1 BUSY")
            self.assertEqual(app.url, URL)

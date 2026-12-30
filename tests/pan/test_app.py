"""Host-only checks. No system bus, host networking changes or radio required."""
from http.client import HTTPConnection
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import yaml

APP = Path(__file__).resolve().parents[2] / "dashie-pan"
sys.path.insert(0, str(APP))
import main
import network
import radio

DEFAULTS = yaml.safe_load((APP / "config.yaml").read_text())["options"]
PATH = "/org/bluez/hci0"
ADDR = "02:00:00:00:00:01"
PEER = PATH + "/dev_" + ADDR.replace(":", "_")


class NetworkTests(unittest.TestCase):
    def test_config(self):
        for url, port in [("http://homeassistant.local", 80),
                          ("https://dash.example.org/dashboard", 443),
                          ("http://10.77.0.1:8123", 8123)]:
            cfg = network.Config(dict(DEFAULTS, dashboard_url=url))
            self.assertEqual(cfg.port, port)
            self.assertIn(f"tcp dport {{ 53, {port} }}", cfg.rules())
        for value in ["https://user:pass@host", "https://host/?key", "http://host:0",
                      "http://host:8571", "http://127.0.0.1", "file:///etc/passwd", "http://x\ny"]:
            with self.assertRaises(ValueError):
                network.Config(dict(DEFAULTS, dashboard_url=value))
        for subnet in ["192.168.1.0/24", "127.0.0.0/29", "8.8.8.0/29", "10.0.0.2/29"]:
            with self.assertRaises(ValueError):
                network.Config(dict(DEFAULTS, subnet=subnet))

    def test_restricted_services(self):
        cfg = network.Config(DEFAULTS)
        self.assertIn("--dhcp-option=3", cfg.dns())
        self.assertIn("--dhcp-option=42," + cfg.ip, cfg.dns())
        self.assertIn("--interface=dashie-pan", cfg.dns())
        self.assertIn("--no-resolv", cfg.dns())
        self.assertIn('oifname "dashie-pan" drop', cfg.rules())
        self.assertIn('meta iif . ether saddr @enrolled', cfg.rules())
        self.assertIn("timeout 6s", cfg.rules())
        self.assertNotIn("flush ruleset", cfg.rules())

    @patch("network.sessions", return_value={})
    @patch("network.run", return_value='[{"dst":"10.77.0.0/16"}]')
    def test_overlap(self, run, sessions):
        n = network.Network(network.Config(DEFAULTS))
        with self.assertRaisesRegex(RuntimeError, "overlaps"):
            n.start()
        n.close()
        self.assertEqual(run.call_count, 1)

    @patch("network.nft")
    @patch("network.socket.if_nametoindex", return_value=10)
    @patch("network.sessions", return_value={ADDR: 12, "02:00:00:00:00:02": 13})
    def test_admission_and_revoke(self, sessions, index, nft):
        n = network.Network(network.Config(DEFAULTS))
        n.index = 10
        n.dns = Mock()
        n.dns.poll.return_value = None
        n.refresh({ADDR})
        self.assertIn("12 . " + ADDR, nft.call_args.args[0])
        self.assertNotIn("13 .", nft.call_args.args[0])
        n.refresh(set())
        self.assertEqual(nft.call_args.args[0].strip(), "flush set bridge dashie_pan enrolled")

    def test_local_answers(self):
        cfg = network.Config(DEFAULTS)
        query = bytes(5) + b"\1" + bytes(6) + b"\rHomeAssistant\5local\0\0\1\0\1"
        self.assertTrue(network.mdns(cfg, query)[1].endswith(socket.inet_aton(cfg.ip)))
        both = query[:5] + b"\2" + query[6:-2] + b"\x80\1\xc0\x0c\0\x1c\0\1"
        self.assertTrue(network.mdns(cfg, both)[0])
        self.assertIsNone(network.mdns(cfg, query.replace(b"Home", b"Some")))
        self.assertIsNone(network.mdns(cfg, query[:15]))
        query = b"#" + bytes(39) + b"12345678"
        answer = network.ntp(query)
        self.assertEqual(len(answer), 48)
        self.assertEqual(answer[24:32], query[-8:])
        self.assertIsNone(network.ntp(answer))


class PairTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch("radio.dbus.SystemBus"):
            self.r = radio.Radio(network.Config(DEFAULTS), Path(tmp.name) / "peers.json")
        r = self.r
        r.owner = ":1.2"
        r.lost = False
        r.bus.get_name_owner.return_value = r.owner
        r.address = "02:00:00:00:00:03"
        r.path = PATH
        r.manager = Mock()
        r.props = Mock()
        r.props.GetAll.return_value = {"Pairable": False, "Discoverable": True}
        r.iface = Mock()
        r.iface.return_value.Get.return_value = False
        r.objects = Mock(return_value={PATH: {radio.ADAPTER: {"Powered": True, "Address": r.address},
                                             radio.SERVER: {}}, PEER: {radio.DEVICE: {"Paired": False, "Address": ADDR}}})
        self.reply, self.error = Mock(), Mock()

    def test_approval(self):
        r = self.r
        r.begin()
        r.prompt(PEER, 12, self.reply, self.error)
        self.assertEqual(r.pending[1], "000012")
        with self.assertRaises(ValueError):
            r.action("approve", "obsolete prompt")
        self.reply.assert_not_called()
        r.action("approve", r.pending[2])
        self.reply.assert_called_once()
        self.assertEqual(r.tick(), set())
        r.objects()[PEER][radio.DEVICE]["Paired"] = True
        self.assertEqual(r.tick(), {ADDR})
        self.assertEqual(json.loads(r.storage.read_text()), {r.address: [ADDR]})
        self.assertFalse(r.registered)
        self.assertEqual([call.args[1] for call in r.props.Set.call_args_list], ["Pairable"] * 2)
        self.assertEqual(r.props.Set.call_args.args[2].variant_level, 1)
        r.action("forget", ADDR)
        r.iface.return_value.RemoveDevice.assert_called_once_with(PEER)
        self.assertEqual(r.tick(), set())

    def test_window(self):
        r = self.r
        r.prompt(PEER, 1, self.reply, self.error)
        r.begin()
        r.prompt(PEER.replace("hci0", "hci1"), 1, self.reply, self.error)
        r.prompt(PEER, 1, self.reply, self.error)
        r.deadline = 1
        r.tick()
        self.assertEqual(self.error.call_count, 3)
        self.reply.assert_not_called()
        self.assertFalse(r.registered)
        self.assertEqual(r.paths(), {})

    def test_missing_network_or_ambiguous_radio(self):
        with self.assertRaisesRegex(RuntimeError, "NetworkServer1"):
            radio.choose({PATH: {radio.ADAPTER: {"Powered": True}}}, "auto")
        objects = self.r.objects()
        objects[PATH + "1"] = objects[PATH]
        with self.assertRaisesRegex(RuntimeError, "Select"):
            radio.choose(objects, "auto")


class IngressTests(unittest.TestCase):
    def test_source(self):
        for address, expected in [("172.30.32.2", True), ("127.0.0.1", False), ("10.77.0.2", False)]:
            self.assertEqual(main.Ingress.verify_request(None, Mock(), (address, 1234)), expected)

    def test_actions(self):
        with main.ThreadingHTTPServer(("127.0.0.1", 0), main.Handler) as server:
            server.app = main.App()
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with patch("main.GLib.idle_add", side_effect=lambda f, *a: f(*a)):
                    conn = HTTPConnection(*server.server_address, timeout=2)
                    conn.request("GET", "/icon.png")
                    self.assertEqual(conn.getresponse().read(), (APP / "icon.png").read_bytes())
                    conn.request("GET", "/state")
                    state = json.load(conn.getresponse())
                    conn.request("POST", "/action", '{"command":"pair"}')
                    self.assertEqual(conn.getresponse().status, 403)
                    conn.request("POST", "/action", '{"command":"pair"}', {"X-Dashie": state["token"]})
                    self.assertIn("error", json.load(conn.getresponse()))
                    conn.close()
            finally:
                server.shutdown()

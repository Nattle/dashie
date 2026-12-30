"""Host workflow tests. Never invoke an installer, container engine or USB tool."""
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import installer as cli


class Installer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "superbird"
        self.root.mkdir()
        self.patch("BSP", self.root)
        self.patch("MAC", True)
        self.find = self.patch("find_release", return_value=(None, None))
        for name, value in [("RECEIPT", self.root / "receipt"), ("clean_commit", mock.Mock(return_value="a" * 40))]:
            patch = mock.patch.object(cli.releases, name, value)
            self.addCleanup(patch.stop)
            patch.start()
        self.run_cmd = self.patch("run")
        self.ask = self.patch("ask")
        self.ready = self.patch("ready", return_value=True)

    def patch(self, name, *args, **kwargs):
        patch = mock.patch.object(cli, name, *args, **kwargs)
        self.addCleanup(patch.stop)
        return patch.start()

    def test_cleanup_scopes_and_private_data(self):
        base = self.root.parent
        outputs = ["superbird/build/tmp/deploy/image.zip", "local-build.json"]
        caches = ["superbird/build/downloads/source", "superbird/build/sstate-cache/task",
                  "superbird/ccache/object", "releases/zip", "superbird/sources/layer", "tools/usb"]
        keep = ["firmware/car-thing/patch.hcd", "superbird/dashie-local/brcm/patch.hcd",
                "backups/emmc.img.partial", "private/car-thing/dashie-local.zip", "checked-url"]
        for name in outputs + caches + keep:
            path = base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.ask.return_value = "yes"
        with mock.patch.object(cli, "MAC", False), mock.patch.dict(cli.os.environ, YOCTO_BUILD_DIR=""):
            with mock.patch.object(sys, "argv", ["./dashie", "clean"]):
                cli.main()
            for name in outputs:
                self.assertFalse((base / name).exists())
            for name in caches + keep:
                self.assertTrue((base / name).exists())
            cli.clean(True, False)
            for name in caches:
                self.assertFalse((base / name).exists())
            for name in keep:
                self.assertTrue((base / name).exists())
        self.run_cmd.assert_not_called()

    def test_clean_preview_and_cancellation(self):
        out = self.root / "build"
        out.mkdir()
        self.ask.return_value = "no"
        with mock.patch.object(subprocess, "check_output", side_effect=["desktop", "carthing-yocto"] * 2):
            with mock.patch.object(sys, "argv", ["./dashie", "clean", "--all", "--dry-run"]):
                cli.main()
            self.ask.assert_not_called()
            with self.assertRaisesRegex(cli.Stop, "Cancelled"):
                cli.clean(True, False)
        self.run_cmd.assert_not_called()
        self.assertTrue(out.exists())

    def test_clean_rejects_redirected_paths(self):
        self.ask.return_value = "yes"
        (self.root / "build").symlink_to(self.root.parent)
        with self.assertRaisesRegex(cli.Stop, "symlink"):
            cli.clean(False, False)
        with mock.patch.object(cli, "MAC", False), mock.patch.dict(cli.os.environ, YOCTO_BUILD_DIR="/"):
            with self.assertRaisesRegex(cli.Stop, "YOCTO_BUILD_DIR"):
                cli.clean(True, False)
        self.ask.assert_not_called()

    def test_offline_preview_and_local_only(self):
        self.ready.return_value = False
        out = self.root / "build"
        out.mkdir()
        with mock.patch.object(subprocess, "check_output") as docker, mock.patch(
                "sys.stderr", new_callable=io.StringIO) as warning:
            cli.clean(True, True)
            self.assertIn("carthing-yocto has not been checked", warning.getvalue())
            self.ask.assert_not_called()
            self.assertTrue(out.exists())
            self.ready.reset_mock()
            self.ask.return_value = "yes"
            with mock.patch.object(sys, "argv", ["./dashie", "clean", "--all", "--local-only"]):
                cli.main()
            self.ready.assert_not_called()
            docker.assert_not_called()
            self.run_cmd.assert_not_called()
            self.assertFalse(out.exists())

    def test_mac_cleanup_starts_desktop_and_requests_separate_consent(self):
        self.ready.side_effect = [False, False, True]
        self.ask.side_effect = ["yes", "no"]
        with mock.patch.object(cli.shutil, "which", return_value="/bin/docker"), mock.patch.object(
                cli.time, "sleep"), mock.patch.object(subprocess, "check_output",
                side_effect=["desktop", "carthing-yocto"]), self.assertRaisesRegex(cli.Stop, "Cancelled"):
            cli.clean(True, False)
        self.run_cmd.assert_called_once_with("open", "-a", "Docker")
        self.assertEqual(self.ask.call_count, 2)

    def test_mac_cleanup_volume(self):
        self.ask.return_value = "yes"
        docker = ["desktop", "carthing-yocto", "desktop"]
        with mock.patch.object(subprocess, "check_output", side_effect=["desktop", "carthing-yocto-other"]):
            cli.clean(True, False)
        self.ask.assert_not_called()
        with mock.patch.object(subprocess, "check_output", side_effect=docker + ["container"]):
            with self.assertRaisesRegex(cli.Stop, "in use"):
                cli.clean(False, False)
        self.run_cmd.assert_not_called()
        with mock.patch.object(subprocess, "check_output", side_effect=(docker + [""]) * 2):
            cli.clean(False, False)
            self.assertIn("volume-nocopy", " ".join(self.run_cmd.call_args.args))
            self.assertTrue(self.run_cmd.call_args.args[-1].endswith("/build/build/tmp"))
            cli.clean(True, False)
            self.run_cmd.assert_called_with("docker", "volume", "rm", "carthing-yocto")

    def fixture(self, *, extra=False, boot=b"test boot", tail=b"test payload"):
        path = cli.archive()
        path.parent.mkdir(parents=True, exist_ok=True)
        steps = [{"type": "bulkcmd", "value": "amlmmc key"}]
        for i in (1, 2):
            steps.append({"type": "writeBootPartition", "value": {
                "hwpart": i, "data": {"filePath": "superbird-boot.bin"}}})
        steps.append({"type": "writeUserArea", "value": {
            "lba": 0, "data": {"filePath": "superbird.wic"}, "sparse": True}})
        if extra:
            steps.append({"type": "bulkcmd", "value": "unexpected"})
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("meta.json", json.dumps(dict(name="dashie-image", metadataVersion=2, steps=steps)))
            z.writestr("superbird-boot.bin", boot)
            wic = bytearray(131072)
            wic[512:520] = b"EFI PART"
            struct.pack_into("<Q", wic, 584, 2)
            struct.pack_into("<QQ", wic, 1056, 8, 255)
            wic[1080:1086] = "env".encode("utf-16le")
            struct.pack_into("<HBHBHHBH", wic, 4096+11, 512, 1, 1, 1, 16, 248, 248, 1)
            wic[5120:5131] = b"DASHIE  HCD"
            struct.pack_into("<HI", wic, 5120+26, 7, cli.firmware.SIZE)
            marker = cli.firmware.DEFAULT.marker
            wic[8192:8192+len(marker)] = marker
            z.writestr("superbird.wic", bytes(wic) + tail)
        return path

    def test_personalize_legacy_import_and_reject_private_release(self):
        fw = cli.firmware
        data = b"p" * fw.SIZE
        source = self.fixture()
        original = source.read_bytes()
        with self.assertRaises(ValueError):
            cli.personalize(cli.verify())
        old = self.root / "dashie-local/brcm" / fw.NAME
        old.parent.mkdir(parents=True)
        old.write_bytes(data)
        with mock.patch.object(fw, "SHA256", hashlib.sha256(data).hexdigest()):
            private, digest = cli.personalize(cli.verify())
            self.assertEqual(digest, cli.digest(private))
            self.assertEqual(source.read_bytes(), original)
            with zipfile.ZipFile(private) as z:
                payload = z.read("superbird.wic")
                self.assertEqual(payload[8192:8192+fw.SIZE], data)
                self.assertEqual(z.read("superbird-boot.bin"), b"test boot")
            with self.assertRaisesRegex(ValueError, "slot"):
                cli.verify(private)
            new = fw.local_path(self.root)
            new.parent.mkdir(parents=True)
            new.write_bytes(bytes(fw.SIZE))
            with self.assertRaises(ValueError):
                fw.load(self.root)

    def test_user_area_offline_retry(self):
        boot = b"x" * (2 << 20)
        source = self.fixture(boot=boot, tail=bytes(512))
        original = cli.digest(source)
        patch = b"p" * cli.firmware.SIZE
        cached = cli.firmware.local_path(self.root)
        cached.parent.mkdir(parents=True)
        cached.write_bytes(patch)
        boot_hash = hashlib.sha256(boot).hexdigest()
        with mock.patch.object(cli.firmware, "SHA256", hashlib.sha256(patch).hexdigest()):
            private, private_hash = cli.personalize(cli.verify())
            output = private.with_name("dashie-user-area.zip")
            with self.assertRaisesRegex(cli.Stop, "readback"):
                cli.prepare_user_area(original, "0" * 64)
            self.assertFalse(output.exists())
            cli.prepare_user_area(original, boot_hash)
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            self.assertEqual(cli.digest(source), original)
            self.assertEqual(cli.digest(private), private_hash)
            with zipfile.ZipFile(output) as z, zipfile.ZipFile(private) as local:
                self.assertEqual(z.namelist(), ["meta.json", "superbird.wic"])
                steps = json.loads(z.read("meta.json"))["steps"]
                self.assertEqual(steps, [{"type": "writeUserArea", "value": {
                    "lba": 0, "sparse": False, "data": {"filePath": "superbird.wic"}}}])
                items = {key: local.read(key) for key in local.namelist()}
                self.assertEqual(z.read("superbird.wic"), items["superbird.wic"])
            previous = cli.digest(output)
            items["superbird.wic"] = items["superbird.wic"][:-1] + b"x"
            with zipfile.ZipFile(private, "w") as z:
                for key, data in items.items():
                    z.writestr(key, data)
            with self.assertRaisesRegex(cli.Stop, "differs"):
                cli.prepare_user_area(original, boot_hash)
            self.assertEqual(cli.digest(output), previous)
            self.run_cmd.assert_not_called()

    def test_recovery_double_read_and_partial_failure(self):
        reader = mock.Mock()
        reader.read.return_value = bytes(512)
        image = cli.recovery.backup(reader, self.root, 512)
        self.assertEqual(image.read_bytes(), bytes(512))
        self.assertEqual(reader.read.call_count, 2)
        reader.read.side_effect = [bytes(512), b"x"*512]
        with self.assertRaisesRegex(OSError, "mismatch"):
            cli.recovery.backup(reader, self.root, 512)
        self.assertEqual(list(self.root.glob("*.img")), [image])

    def test_usb_reader_commands_are_read_only(self):
        dev = mock.Mock()
        dev.ctrl_transfer.side_effect = lambda a,b,c,d,e: (
            bytes.fromhex("00 07 00 10 00 00 00 00") if b == 0x20 else
            len(e) if b == 0x34 else bytes(e))
        dev.read.side_effect = [b"success"]*4 + [bytes(65536), bytes(512)]
        reader = cli.recovery.Reader(dev)
        self.assertEqual(reader.read(512, 66048), bytes(66048))
        cmds = [c.args[4].rstrip(b"\0") for c in dev.ctrl_transfer.call_args_list if c.args[1] == 0x34]
        self.assertEqual(cmds, [b"mmc dev 1", b"amlmmc key", b"mmc read 0x1080000 0x1 0x81",
                                b"upload mem 0x1080000 normal 0x10200"])

    def test_firmware_backup_boundary_and_invalid_replacement(self):
        fw = cli.firmware
        data = fw.HEADER + bytes(fw.SIZE - len(fw.HEADER))
        backup = self.root / "backup.img"
        dest = fw.local_path(self.root)
        with mock.patch.object(fw, "SHA256", hashlib.sha256(data).hexdigest()):
            backup.write_bytes(bytes(fw.CHUNK - 2) + data + b"other private data")
            fw.recover(self.root, backup, None)
            self.assertEqual(dest.read_bytes(), data)
            self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
            backup.write_bytes(data[:-1] + b"x")
            with self.assertRaises(ValueError):
                fw.recover(self.root, backup, None)
            self.assertEqual(dest.read_bytes(), data)
            with self.assertRaises(ValueError):
                fw.extract(io.BytesIO(data[:-1]))

    def test_firmware_ssh_requires_verified_output_and_success(self):
        fw = cli.firmware
        data = bytes(fw.SIZE)
        with mock.patch.object(fw, "SHA256", hashlib.sha256(data).hexdigest()), mock.patch.object(
                fw.subprocess, "Popen") as ssh:
            proc = ssh.return_value.__enter__.return_value
            proc.stdout = io.BytesIO(data)
            proc.wait.return_value = 0
            self.assertEqual(fw.from_ssh("root@device"), data)
            proc.stdout = io.BytesIO(data)
            proc.wait.return_value = 1
            with self.assertRaises(ValueError):
                fw.from_ssh("root@device")
            with self.assertRaises(ValueError):
                fw.from_ssh("-option")
            self.assertEqual(ssh.call_count, 2)

    def test_retry_syncs_only_changed_inputs(self):
        src = self.root / "source"
        dst = self.root / "layer"
        src.mkdir()
        (src / "recipe").write_text("old")
        (src / "keep").write_text("keep")
        cli.sync_input(src, dst)
        cli.os.utime(dst / "keep", (100, 100))
        (dst / "obsolete").mkdir()
        (src / "recipe").write_text("new")
        (src / "extra").write_text("added")
        cli.sync_input(src, dst)
        self.assertEqual((dst / "keep").stat().st_mtime, 100)
        self.assertEqual((dst / "recipe").read_text(), "new")
        self.assertEqual((dst / "extra").read_text(), "added")
        self.assertFalse((dst / "obsolete").exists())

    def test_logs_during_retry(self):
        build = self.root / "build dir"
        logs = build / "tmp/log/cooker/superbird"
        logs.mkdir(parents=True)
        (logs / "20261230000200.log").write_text("ERROR: failed unpack\nNOTE: Tasks Summary: 4 failed.\n")
        retry = ("WARNING: Unable to connect to hash equivalence server\n"
                 "Sstate summary: Wanted 10 Local 1 Mirrors 7 Missed 2 Current 50 (80% match, 96% complete)\n"
                 "NOTE: Running task 1700 of 5659 (a.bb:do_compile)\n")
        (logs / "20261230000300.log").write_text(retry)

        def report(*args):
            return subprocess.check_output([sys.executable, "-B", cli.__file__, "logs", *args],
                                           env=dict(cli.os.environ, YOCTO_BUILD_DIR=str(build)), text=True)

        if sys.platform == "darwin":
            self.skipTest("local filesystem log fixture requires Linux")
        temp = build / "tmp/work/aarch64-linux/llvm-native/22.1.3/temp"
        temp.mkdir(parents=True)
        (temp / "log.do_compile.521").write_text("FAILED: test.o\nfatal error: Killed\n" + "other\n"*30)
        (logs / "20261230000100.log").write_text(
            "ERROR: old\nERROR: Logfile of failure stored in: "
            "/build/build/tmp/work/aarch64-linux/llvm-native/22.1.3/temp/log.do_compile.521\n")
        self.assertIn("fatal error: Killed", report("--previous", "--tasks"))
        failure = report()
        self.assertIn("failed unpack", failure)
        self.assertIn("4 failed", failure)
        self.assertNotIn("old", failure)
        self.assertIn("hash equivalence server", report("--latest"))
        self.assertIn("Mirrors 7", report("--latest"))
        self.assertIn("Task starts logged: 1 (do_compile: 1)", report("--latest"))
        self.assertEqual(report("--latest", "--full"), retry)

    def test_stats_reports_completed_tasks_and_matching_console(self):
        build = self.root / "build dir"
        stats = build / "tmp/buildstats"
        now = stats / "20261230000200"
        gtk = now / "gtk+3-3.24-r0"
        gtk.mkdir(parents=True)
        old = stats / "20261230000100"
        old.mkdir()
        (old / "build_stats").write_text("Elapsed time: 567 seconds\n")
        (now / "build_stats").write_text("Elapsed time: 234 seconds\nCPU usage: 40.0%\n")
        logs = build / "tmp/log/cooker/superbird"
        logs.mkdir(parents=True)
        (logs / (now.name + ".log")).write_text("Sstate summary: Wanted 4 Local 1 Mirrors 2 Missed 1\n")
        (gtk / "do_compile").write_text(
            "Started: 1\nElapsed time: 12.31 seconds\nChild rusage ru_maxrss: 524288\n"
            "Status: FAILED \nEnded: 13.31\nStarted: 15\nElapsed time: 10.00 seconds\n"
            "Status: PASSED\nEnded: 25\n")
        (gtk / "do_install").write_text("Started: 26\n")
        other = now / "zlib-native-1.3-r0"
        other.mkdir()
        (other / "do_populate_sysroot_setscene").write_text(
            "Elapsed time: 0.80 seconds\nStatus: PASSED\nEnded: 40\n")
        (other / "do_compile").symlink_to(gtk / "do_compile")

        def report(which="latest", recipe=""):
            return subprocess.check_output(["sh", str(cli.ROOT / "image/build_stats.sh"), str(build),
                                            which, recipe], text=True)

        result = report()
        self.assertIn("Mirrors 2", result)
        self.assertIn("Compile attempts 2 (22.3 task-seconds), successful cache restores 1", result)
        self.assertIn("512  FAILED", result)
        self.assertLess(result.index("12.31"), result.index("10.00"))
        self.assertIn("Unfinished task gtk+3-3.24-r0 / do_install", result)
        self.assertIn("567 seconds", report("previous"))
        self.assertNotIn("zlib", report(recipe="gtk+3"))
        self.assertIn("No matching completed", report(recipe="absent"))

        earlier = old / gtk.name
        earlier.mkdir()
        (earlier / "do_compile").write_text("Started: 1\nElapsed time: 2.5 seconds\nStatus: PASSED\nEnded: 3.5\nStarted: 4\n")
        (earlier / "do_recipe_qa_setscene").write_text("Elapsed time: 1 seconds\nStatus: PASSED\nEnded: 2\n")
        (earlier / "do_package_setscene").write_text("Elapsed time: 1 seconds\nStatus: FAILED\nEnded: 2\n")
        (other / "do_package_write_ipk_setscene").write_text("Elapsed time: 1 seconds\nStatus: PASSED\nEnded: 2\n")
        history = report("cache")
        self.assertIn("2 recorded runs", history)
        self.assertIn("24.81 2 1 1 0 1 1 gtk+3-3.24-r0", history)
        self.assertIn("0.00 0 0 0 2 0 0 zlib-native-1.3-r0", history)
        self.assertNotIn("zlib", report("cache", "gtk+3"))

    def test_mac_cache_history_reads_development_volume(self):
        with mock.patch.object(sys, "argv", ["./dashie", "stats", "--cache", "llvm-native"]), \
                mock.patch.object(subprocess, "run") as execute:
            cli.main()
        command = execute.call_args.args[0]
        self.assertIn("readonly", " ".join(command))
        self.assertEqual(command[-3:], ["/build/build", "cache", "llvm-native"])

    def test_mac_release_stats_read_only(self):
        with mock.patch.object(sys, "argv", ["./dashie", "stats", "gtk+3", "--previous", "--release"]), \
                mock.patch.object(subprocess, "run") as execute:
            cli.main()
        command = execute.call_args.args[0]
        self.assertIn("readonly", " ".join(command))
        self.assertEqual(command[-3:], ["/build/build/release", "previous", "gtk+3"])
        self.assertEqual(Path(execute.call_args.kwargs["stdin"].name).name, "build_stats.sh")

    def test_mac_logs_are_read_only(self):
        with mock.patch.object(subprocess, "run") as execute:
            cli.logs(False, False)
        self.assertEqual(execute.call_args_list[0].args[0], ["docker", "volume", "inspect", "carthing-yocto"])
        command = execute.call_args.args[0]
        self.assertIn("type=volume,src=carthing-yocto,dst=/build,readonly,volume-nocopy", command)
        self.assertIn("/build/build", command)
        self.run_cmd.assert_not_called()

    def test_default_guided_mac_build_stops_before_flash(self):
        self.fixture()
        self.ask.return_value = "yes"
        self.assertFalse(cli.FLASH_VALIDATED)
        deps = self.patch("dependencies")
        self.patch("prepare")
        flash = self.patch("flash")
        with mock.patch.object(cli.setup_pc, "check") as check, mock.patch.object(
                sys, "argv", ["./dashie"]), mock.patch.dict(cli.os.environ):
            cli.main()
        check.assert_called_once_with("http://homeassistant.local:8123")
        deps.assert_called_once_with()
        setup, build, copy = self.run_cmd.call_args_list
        self.assertEqual(setup.args, ("just", "macos-setup"))
        self.assertEqual(build.args[0], "kas-container")
        self.assertIn("KAS_BUILD_DIR=/build/build -v carthing-yocto:/build", build.args[2])
        self.assertEqual(build.args[-2:], ("build", "kas/dashie-lowmem.yml"))
        self.assertIn("carthing-yocto:/build:ro", copy.args)
        self.assertEqual(copy.args[-2], f"/build/build/tmp/deploy/images/superbird/{cli.ARCHIVE}")
        build_env = self.run_cmd.call_args_list[1].kwargs["env"]
        self.assertNotIn("YOCTO_LOWMEM", build_env)
        self.assertEqual(build_env["KAS_CONTAINER_ENGINE"], "docker")
        flash.assert_not_called()
        self.ask.assert_called_once()
        self.assertFalse(cli.releases.RECEIPT.exists())

    def test_guided_reuses_previous_patch_before_hold(self):
        path = self.fixture()
        patch = self.root / "dashie-local/brcm" / cli.firmware.NAME
        patch.parent.mkdir(parents=True)
        patch.write_bytes(b"x" * cli.firmware.SIZE)
        self.patch("dependencies")
        self.patch("build", return_value=cli.verify())
        flash = self.patch("flash")
        with mock.patch.object(cli.setup_pc, "check"), mock.patch.object(
                cli.firmware, "SHA256", cli.digest(patch)):
            cli.guided(cli.setup_pc.DEFAULT_URL, source=True)
        self.assertTrue((self.root.parent / "private/car-thing/dashie-local.zip").is_file())
        self.assertEqual(cli.verify()[0], path)
        flash.assert_not_called()

    def test_release_skips_build_tools(self):
        client = mock.Mock()
        client.download.return_value = self.fixture(), "mock"
        self.find.return_value = client, {"tag_name": "v1.0.0"}
        deps = self.patch("dependencies")
        build = self.patch("build")
        with mock.patch.object(cli.setup_pc, "check"):
            cli.guided(cli.setup_pc.DEFAULT_URL)
        client.download.assert_called_once()
        self.ask.assert_not_called()
        deps.assert_not_called()
        build.assert_not_called()

    def test_missing_release_decline_does_not_install(self):
        self.ask.return_value = "n"
        deps = self.patch("dependencies")
        with self.assertRaisesRegex(cli.Stop, "Cancelled"):
            cli.guided(cli.setup_pc.DEFAULT_URL)
        deps.assert_not_called()

    def test_prepare_selects_shared_state_without_touching_build(self):
        (self.root / ".git").mkdir()
        (self.root / "kas").mkdir()
        cache = self.root / "build/sstate-cache"
        cache.mkdir(parents=True)
        entry = cache / "existing"
        entry.touch()
        selected = self.root / "kas/dashie-sstate.yml"
        with mock.patch.dict(cli.os.environ), mock.patch.object(cli.shutil, "which", return_value="git"), \
                mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0, stdout=cli.PIN)):
            for mode in ("bridgething", "local", "yocto", None):
                if mode:
                    cli.os.environ["DASHIE_SSTATE"] = mode
                else:
                    cli.os.environ.pop("DASHIE_SSTATE", None)
                cli.prepare()
                config = selected.read_text()
                self.assertIn("kas/dashie-sstate.yml", (self.root / "kas/dashie.yml").read_text())
                self.assertEqual("https://sstate.bridgething.com/" in config, mode in ("bridgething", None))
                self.assertEqual("https://sstate.yoctoproject.org/all/PATH" in config, mode != "local")
                self.assertEqual("wss://hashserv.yoctoproject.org/ws" in config, mode == "yocto")
                self.assertEqual("wss://hashserv.bridgething.com/ws" in config, mode in ("bridgething", None))
                if mode in ("bridgething", None):
                    self.assertLess(config.index("sstate.bridgething.com"), config.index("sstate.yoctoproject.org"))
                self.assertNotIn("http://", config)
                self.assertTrue(entry.exists())
            cli.os.environ["DASHIE_SSTATE"] = "bridgething"
            cli.prepare(release=True)
            self.assertNotIn("bridgething.com", selected.read_text())
            self.assertIn("sstate.yoctoproject.org", selected.read_text())
            self.assertIn("wss://hashserv.yoctoproject.org/ws", selected.read_text())
            overlay = (self.root / "kas/dashie-release.yml").read_text()
            for folder in ("tmp", "sstate-cache", "downloads", "ccache", "cache"):
                self.assertIn('${TOPDIR}/release/' + folder + '"', overlay)
            cli.os.environ["DASHIE_SSTATE"] = "../other"
            with self.assertRaisesRegex(cli.Stop, "DASHIE_SSTATE"):
                cli.prepare()

    def test_release_build_isolated_on_both_hosts(self):
        prepare = self.patch("prepare")
        self.patch("dependencies")
        with mock.patch.dict(cli.os.environ, YOCTO_BUILD_DIR="", DASHIE_SSTATE="bridgething",
                             SSTATE_DIR="/dev-cache"), mock.patch.object(sys, "argv", ["./dashie", "build", "--release"]):
            release = cli.archive(release=True)
            release.parent.mkdir(parents=True)
            self.fixture().rename(release)
            for mac in (True, False):
                with mock.patch.object(cli, "MAC", mac):
                    self.run_cmd.reset_mock()
                    cli.main()
                    prepare.assert_called_with(release=True)
                    cmd = next(c for c in self.run_cmd.call_args_list if c.args[0] == "kas-container")
                    self.assertTrue(cmd.args[-1].endswith(":kas/dashie-release.yml"))
                    self.assertNotIn("SSTATE_DIR", cmd.kwargs["env"])
                    self.assertNotIn("DASHIE_SSTATE", cmd.kwargs["env"])
                    if mac:
                        self.assertIn("/build/build/release/tmp/", " ".join(self.run_cmd.call_args.args))
                    receipt = json.loads(cli.releases.RECEIPT.read_text())
                    self.assertEqual(receipt["profile"], "yocto-release")
                    self.assertEqual(receipt["sha256"], cli.digest(release))

    def test_linux_lowmem_is_opt_in(self):
        self.patch("MAC", False)
        self.patch("prepare")
        self.fixture()
        for value, target in [("", "dashie"), ("1", "dashie-lowmem")]:
            with mock.patch.dict(cli.os.environ, YOCTO_LOWMEM=value):
                cli.build()
                self.assertEqual(self.run_cmd.call_args.args, ("just", "build", target))
                self.assertNotIn("YOCTO_LOWMEM", self.run_cmd.call_args.kwargs["env"])
                self.assertEqual(cli.os.environ["YOCTO_LOWMEM"], value)

    def test_failed_compile_does_not_use_existing_zip(self):
        self.fixture()
        self.patch("MAC", False)
        self.patch("prepare")
        verify = self.patch("verify")
        self.run_cmd.side_effect = subprocess.CalledProcessError(1, "just")
        with self.assertRaises(subprocess.CalledProcessError):
            cli.build()
        verify.assert_not_called()

    def test_mac_installer_lists_only_missing_packages(self):
        with mock.patch.object(cli.shutil, "which", side_effect=lambda name: name == "brew"):
            self.ask.return_value = "n"
            with self.assertRaises(cli.Stop):
                cli.install(["just", "kas-container", "docker"])
            self.run_cmd.assert_not_called()
            self.ask.return_value = "yes"
            cli.install(["just", "kas-container", "docker"])
        self.assertEqual([c.args for c in self.run_cmd.call_args_list], [
            ("brew", "install", "just", "pipx"),
            ("brew", "install", "--cask", "docker-desktop"),
            ("pipx", "install", "kas==5.5")])

    def test_doctor_never_installs(self):
        self.patch("requirements", return_value=["just"])
        with self.assertRaises(cli.Stop):
            cli.dependencies(inspect=True)
        self.ask.assert_not_called()
        self.run_cmd.assert_not_called()

    def test_archive_checks(self):
        with self.assertRaises(cli.Stop):
            cli.verify()
        path = self.fixture(extra=True)
        with self.assertRaisesRegex(cli.Stop, "instructions"):
            cli.verify()
        self.fixture()
        path.write_bytes(path.read_bytes().replace(b"test payload", b"fake payload"))
        with self.assertRaisesRegex(cli.Stop, "CRC"):
            cli.verify()

    def test_ambiguous_flash_metadata(self):
        for replacement in ['"hwpart": true', '"hwpart": 1.0', '"hwpart": 2, "hwpart": 1']:
            path = self.fixture()
            with zipfile.ZipFile(path) as archive:
                meta = archive.read("meta.json").decode()
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("meta.json", meta.replace('"hwpart": 1', replacement))
                archive.writestr("superbird-boot.bin", b"test boot")
                archive.writestr("superbird.wic", b"test payload")
            with self.subTest(replacement=replacement), self.assertRaises(cli.Stop):
                cli.verify()

    def test_flash_hold_cannot_be_overridden_by_environment(self):
        usb = self.patch("usb_targets")
        with mock.patch.dict(cli.os.environ, FLASH_VALIDATED="1"), self.assertRaisesRegex(
                cli.Stop, "disabled"):
            cli.flash()
        usb.assert_not_called()
        self.run_cmd.assert_not_called()

    def test_future_flash_consent_and_rechecks(self):
        # Exercise the future release path with all external actions mocked.
        self.patch("FLASH_VALIDATED", True)
        self.patch("dependencies")
        usb = self.patch("usb_targets", return_value=[("usb1", "GX-CHIP")])
        path = self.fixture()
        self.patch("personalize", side_effect=lambda verified: verified)
        cached = cli.firmware.local_path(self.root)
        cached.parent.mkdir(parents=True)
        cached.touch()
        self.ask.side_effect = ["", "yes"]
        with self.assertRaisesRegex(cli.Stop, "cancelled"):
            cli.flash()
        self.ask.side_effect = ["", "FLASH"]
        usb.side_effect = [[("usb1", "GX-CHIP")], [("usb2", "GX-CHIP")]]
        with self.assertRaisesRegex(cli.Stop, "changed"):
            cli.flash()
        usb.side_effect = None
        def replace_image(prompt):
            if "Type FLASH" in prompt:
                path.write_bytes(b"changed")
                return "FLASH"
            return ""
        self.ask.side_effect = replace_image
        with self.assertRaisesRegex(cli.Stop, "changed"):
            cli.flash()
        self.run_cmd.assert_not_called()
        self.fixture()
        self.ask.side_effect = ["", "FLASH"]
        with mock.patch.object(subprocess, "run", return_value=mock.Mock(returncode=0, stdout="done!")) as cmd:
            cli.flash()
            self.assertEqual(cmd.call_args.args[0], ["flashthing-cli", path])

    def test_reject_ambiguous_or_wrong_mode(self):
        usb = self.patch("usb_targets")
        for devices in ([], [("one", None)], [("one", "GX-CHIP"), ("two", "GX-CHIP")]):
            usb.return_value = devices
            with self.assertRaises(cli.Stop):
                cli.target()

    def test_after_release_handoff_only_after_success(self):
        self.patch("FLASH_VALIDATED", True)
        self.patch("dependencies")
        build = self.patch("build")
        flash = self.patch("flash")
        self.ask.side_effect = ["https://ha.example", "/dev/test"]
        with mock.patch.object(cli.setup_pc, "check", side_effect=[OSError(), None]), mock.patch.object(
                cli.setup_pc, "setup") as setup:
            cli.guided("http://homeassistant.local", source=True)
        flash.assert_called_once_with(build.return_value)
        setup.assert_called_once_with("/dev/test")

"""Exercise the release workflow without contacting GitHub or running a build."""
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cache_snapshot
import installer as cli
import releases as r


class Releases(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.patch("ROOT", self.root)
        self.patch("RECEIPT", self.root / "receipt")
        self.patch("CACHE", self.root / "cache")
        self.patch("authenticated", return_value=False)
        self.github = r.GitHub()
        self.github.fetch = mock.Mock()
        self.release = dict(tag_name="v1.0.0", prerelease=False, draft=False)

    def patch(self, name, *args, **kwargs):
        patch = mock.patch.object(r, name, *args, **kwargs)
        self.addCleanup(patch.stop)
        return patch.start()

    def test_origin(self):
        (self.root / ".git").mkdir()
        remote = self.patch("git")
        for example in ["git@github.com:org/project.git", "https://github.com/org/project"]:
            remote.return_value = example
            self.assertEqual(r.repository(), "org/project")
        remote.return_value = "https://github.com.fake/org/project"
        with self.assertRaises(r.ReleaseError):
            r.repository()

    def test_latest_or_explicit(self):
        self.github.fetch.return_value = self.release
        self.assertEqual(self.github.find(), self.release)
        self.github.fetch.assert_called_once_with("/releases/latest")
        self.release.update(prerelease=True, tag_name="v1.0.0-rc.1")
        with self.assertRaises(r.ReleaseError):
            self.github.find()
        self.assertEqual(self.github.find("v1.0.0-rc.1"), self.release)
        self.release["draft"] = True
        with self.assertRaises(r.ReleaseError):
            self.github.find("v1.0.0-rc.1")
        for bad in ("../../other", "--draft", "v1.0.0-..", "v1.0.0\n"):
            with self.assertRaises(r.ReleaseError):
                r.tag_name(bad)

    def test_missing_and_inaccessible(self):
        self.github.fetch.side_effect = [None, {}, None, None]
        self.assertIsNone(self.github.find())
        with self.assertRaises(r.AccessError):
            self.github.find()

    def test_authenticated_asset_stream(self):
        self.github.use_gh = True
        target = mock.Mock()
        with mock.patch.object(r.subprocess, "run") as invoke:
            invoke.return_value.returncode = 0
            r.GitHub.fetch(self.github, "/releases/assets/123", target)
            self.assertEqual(invoke.call_args.kwargs["stdout"], target)
            self.assertIn("Accept: application/octet-stream", invoke.call_args.args[0])

    def test_verified_cache_and_failed_replacement(self):
        body = b"test archive content"
        sha = hashlib.sha256(body).hexdigest()
        data = [f"{sha}  {r.ARCHIVE}\n".encode(), body]
        assets = [dict(name=name, state="uploaded", id=i, size=len(data[i]))
                  for i, name in enumerate((r.CHECKSUM, r.ARCHIVE))]
        self.release.update(assets=assets)
        self.github.fetch.side_effect = lambda suffix, out: out.write(data[int(suffix[-1])])

        def verify(path, expected):
            self.assertEqual(cli.digest(path), expected)
            return path, expected

        path, checksum = self.github.download(self.release, verify)
        self.assertEqual(checksum, sha)
        self.assertEqual(path.read_bytes(), body)
        self.github.download(self.release, verify)
        self.assertEqual(self.github.fetch.call_count, 3)  # recheck sidecar, reuse ZIP
        data[0] = f"{'0' * 64}  {r.ARCHIVE}\n".encode()
        with self.assertRaisesRegex(cli.Stop, "SHA-256"):
            self.github.download(self.release, cli.verify)
        self.assertEqual(path.read_bytes(), body)
        assets[1]["digest"] = "sha256:" + sha
        with self.assertRaisesRegex(r.ReleaseError, "disagree"):
            self.github.download(self.release, verify)
        assets.pop()
        with self.assertRaisesRegex(r.ReleaseError, "complete"):
            self.github.download(self.release, verify)

    def test_distribution_hold_blocks_drafts_and_public_releases(self):
        run = mock.Mock()
        approve = mock.Mock()
        for public in (False, True):
            with self.assertRaisesRegex(r.ReleaseError, "firmware"):
                r.publish("v1.0.0", None, approve, run, public=public)
        approve.assert_not_called()
        run.assert_not_called()

    def test_draft_from_clean_local_build(self):
        self.patch("DISTRIBUTION_CLEARED", True)
        commit = "a" * 40
        path = self.root / r.ARCHIVE
        path.write_bytes(b"build")
        sha = cli.digest(path)
        head = self.patch("clean_commit", return_value=commit)
        self.patch("authenticated", return_value=True)
        self.patch("git", return_value="")
        run = mock.Mock()
        approve = mock.Mock()
        with mock.patch.object(r.GitHub, "fetch", return_value={"sha": commit}):
            with self.assertRaises(r.ReleaseError):
                r.publish("v1.0.0", (path, sha), approve, run)
            r.RECEIPT.write_text(json.dumps({"commit": commit, "sha256": sha}))
            with self.assertRaisesRegex(r.ReleaseError, "build --release"):
                r.publish("v1.0.0", (path, sha), approve, run)
            r.record_build(commit, sha)
            r.publish("v1.0.0", (path, sha), approve, run)
            approve.assert_called_once()
            args = run.call_args.args
            self.assertEqual(args[:4], ("gh", "release", "create", "v1.0.0"))
            self.assertIn("--draft", args)
            self.assertIn(commit, args)
            self.assertEqual(Path(args[5]).name, r.CHECKSUM)
            head.return_value = "b" * 40
            with self.assertRaises(r.ReleaseError):
                r.publish("v1.1.0", (path, sha), approve, run)
            run.assert_called_once()

    def test_cache_snapshot(self):
        root = self.root / "ci-cache"
        dest = self.root / "snapshot"
        files = ["sstate/a.tar.zst", "sstate/a.tar.zst.siginfo", "sstate/incomplete.tar.zst",
                 "downloads/src.gz", "downloads/src.gz.done", "downloads/unfinished",
                 "ccache/arm/recipe/entryR", "ccache/arm/recipe/otherM", "tmp/deploy/installer.zip"]
        for name in files:
            path = root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(b"data")
        cache_snapshot.snapshot(root, dest, {"sstate": 3000, "downloads": 2000, "ccache": 1100})
        staged = {str(f.relative_to(dest)) for f in dest.rglob("*") if f.is_file()}
        self.assertEqual(staged - set(files[6:8]), {files[0], files[1], files[3]})
        self.assertEqual(len(staged), 4)
        self.assertTrue(all((root / name).is_file() for name in files))

"""GitHub distribution of locally built Dashie installers."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".build/releases"
RECEIPT = ROOT / ".build/local-build.json"
ARCHIVE = "dashie-image-superbird-flashthing.zip"
CHECKSUM = ARCHIVE + ".sha256"
LIMIT = 2 ** 31


# Only generic installers are candidates for distribution.
# Review the entire payload and source/notice obligations before changing this.
DISTRIBUTION_CLEARED = False


class ReleaseError(Exception):
    pass


class AccessError(ReleaseError):
    pass


def require_distribution():
    if not DISTRIBUTION_CLEARED:
        raise ReleaseError("Installer uploads are disabled pending review of the generic "
                           "image, firmware exclusions and notices. See README.md.")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def repository():
    if not (ROOT / ".git").exists():
        return "Nattle/dashie"
    remote = git("remote", "get-url", "origin")
    match = re.fullmatch(r"(?:https://github\.com/|(?:ssh://)?git@github\.com[:/])"
                         r"([\w.-]+/[\w.-]+?)(?:\.git)?/?", remote, flags=re.ASCII)
    if not match or any(part in (".", "..") for part in match[1].split("/")):
        raise ReleaseError("Expected a github.com origin. Use ./dashie build for local sources.")
    return match[1]


def tag_name(value):
    if not isinstance(value, str) or not re.fullmatch(
            r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[A-Za-z0-9][A-Za-z0-9.-]*)?", value):
        raise ReleaseError("Use a version tag such as v1.0.0 or v1.0.0-rc.1.")
    if ".." in value or value.endswith("."):
        raise ReleaseError("Invalid release tag.")
    return value


def authenticated():
    return bool(shutil.which("gh")) and subprocess.run(
        ["gh", "auth", "status", "--hostname", "github.com"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


class GitHub:
    def __init__(self):
        self.repo = repository()
        self.use_gh = authenticated()

    def fetch(self, suffix, output=None):
        """Use gh for private assets so credentials never enter redirect URLs."""
        route = f"repos/{self.repo}{suffix}"
        accept = "application/octet-stream" if output else "application/vnd.github+json"
        if self.use_gh:
            result = subprocess.run(["gh", "api", "--hostname", "github.com",
                                     "-H", "Accept: " + accept, route],
                                    stdout=output or subprocess.PIPE, stderr=subprocess.PIPE)
            if result.returncode:
                if not output and b"HTTP 404" in result.stderr:
                    return None
                raise ReleaseError("GitHub request failed. " + result.stderr.decode(errors="replace").strip())
            if not output:
                return json.loads(result.stdout)
        else:
            req = Request("https://api.github.com/" + route,
                          headers={"Accept": accept, "User-Agent": "Dashie-installer"})
            try:
                with urlopen(req, timeout=60) as response:
                    if output:
                        shutil.copyfileobj(response, output, 1024 * 1024)
                    else:
                        return json.load(response)
            except HTTPError as exc:
                if not output and exc.code == 404:
                    return None
                raise

    def find(self, tag=None):
        suffix = "/tags/" + tag_name(tag) if tag else "/latest"
        print(f"Checking {self.repo} for {tag or 'the latest stable release'}…", flush=True)
        release = self.fetch("/releases" + suffix)
        if release is None:
            if self.fetch("") is None:
                raise AccessError(f"Cannot access {self.repo}. Check origin and run gh auth login with repository access.")
            if tag:
                raise ReleaseError(f"Release {tag} was not found.")
            return None
        if release.get("draft") or (not tag and release.get("prerelease")):
            raise ReleaseError("Expected a published release. Select prereleases explicitly by tag.")
        actual = tag_name(release["tag_name"])
        if tag and actual != tag:
            raise ReleaseError("GitHub returned a different version.")
        print(f"Found {self.repo} {actual}")
        return release

    def download(self, release, verify):
        tag = tag_name(release["tag_name"])
        folder = CACHE / self.repo / tag
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / ARCHIVE
        assets = {}
        for name, limit in [(CHECKSUM, 1024), (ARCHIVE, LIMIT - 1)]:
            matches = [a for a in release["assets"] if a["name"] == name]
            if (len(matches) != 1 or matches[0]["state"] != "uploaded"
                    or not 0 < matches[0]["size"] <= limit):
                raise ReleaseError(f"Release {tag} needs one complete {name} asset.")
            assets[name] = matches[0]

        def fetch_asset(dest):
            asset = assets[dest.name]
            with dest.open("wb") as out:
                self.fetch(f"/releases/assets/{int(asset['id'])}", out)
            if dest.stat().st_size != asset["size"]:
                raise ReleaseError(f"Incomplete download of {dest.name}.")

        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            sidecar = Path(tmp) / CHECKSUM
            fetch_asset(sidecar)
            fields = sidecar.read_text(encoding="ascii").split()
            if len(fields) != 2 or fields[1] != ARCHIVE or not re.fullmatch("[0-9a-f]{64}", fields[0]):
                raise ReleaseError("Invalid release checksum file.")
            expected = fields[0]
            reported = assets[ARCHIVE].get("digest")
            if reported and reported != "sha256:" + expected:
                raise ReleaseError("GitHub and release checksums disagree.")
            if path.is_file() and not path.is_symlink() and digest(path) == expected:
                print("Using cached release", tag)
                result = verify(path, expected)
            else:
                print(f"Downloading {tag} ({assets[ARCHIVE]['size'] / 1048576:.1f} MiB)…", flush=True)
                candidate = Path(tmp) / ARCHIVE
                fetch_asset(candidate)
                verify(candidate, expected)
                candidate.replace(path)
                result = path, expected
            sidecar.replace(folder / CHECKSUM)
        print("Verified release", path)
        return result


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def clean_commit():
    if not (ROOT / ".git").exists() or git("status", "--porcelain"):
        return None
    return git("rev-parse", "HEAD")


def record_build(commit, checksum):
    if commit and commit == clean_commit():
        RECEIPT.parent.mkdir(exist_ok=True)
        RECEIPT.write_text(json.dumps({"commit": commit, "sha256": checksum, "profile": "yocto-release"}))
    else:
        print("Local use only. Release builds require a clean, unchanged Git checkout.")


def publish(tag, verified, approve, run, public=False, prerelease=False):
    require_distribution()
    tag = tag_name(tag)
    repo = repository()
    path, checksum = verified
    commit = clean_commit()
    if not commit or not RECEIPT.is_file() or json.loads(RECEIPT.read_text()) != {
            "commit": commit, "sha256": checksum, "profile": "yocto-release"}:
        raise ReleaseError("Run ./dashie build --release from a clean checkout of the commit being released.")
    if path.stat().st_size >= LIMIT:
        raise ReleaseError("GitHub requires each asset to be smaller than 2 GiB.")
    if not authenticated():
        raise AccessError("Install GitHub CLI and run gh auth login with repository write access.")
    if git("ls-remote", "--tags", "origin", f"refs/tags/{tag}"):
        raise ReleaseError("Tag already exists. Choose a new version.")
    if not GitHub().fetch("/commits/" + commit):
        raise ReleaseError("Push the build commit to origin before creating a release.")
    prerelease = prerelease or "-" in tag
    flags = [] if public else ["--draft"]
    if prerelease:
        flags.append("--prerelease")
    kind = "prerelease" if prerelease else "release"
    action = "Publish" if public else "Upload draft"
    print(f"{repo} • {tag} • {commit}\n{path}\nSHA-256 {checksum}")
    approve(f"{action} {kind} {tag} on {repo}?")
    with tempfile.TemporaryDirectory(dir=RECEIPT.parent) as tmp:
        # Freeze the contents and the stable asset name even when the build
        # output is a symlink pointing to a timestamped Yocto artifact.
        staged = Path(tmp) / ARCHIVE
        shutil.copyfile(path, staged)
        if digest(staged) != checksum:
            raise ReleaseError("Installer changed during release preparation.")
        sidecar = Path(tmp) / CHECKSUM
        sidecar.write_text(f"{checksum}  {ARCHIVE}\n", encoding="ascii")
        run("gh", "release", "create", tag, str(staged), str(sidecar),
            "--repo", "github.com/" + repo, "--target", commit,
            "--title", "Dashie " + tag, "--generate-notes", *flags)

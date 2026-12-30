"""Guided host setup, image build and guarded USB installation."""
import argparse
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import termios
import time
import zipfile

import firmware
import recovery
import releases
from releases import digest
import setup_pc

ROOT = setup_pc.ROOT
BSP = ROOT / ".build/superbird"
PIN = "6c72b0afe0c461f5e14b6256d949737f32d74055"
ARCHIVE = releases.ARCHIVE
MAC = sys.platform == "darwin"
# Release decision only. No CLI or environment override.
FLASH_VALIDATED = False
HOLD = ("Flashing is disabled pending device and recovery tests. "
        "No device was written. The full installer replaces user storage, boot0 and boot1.")


class Stop(Exception):
    pass


def run(*args, cwd=ROOT, env=None):
    print("+", shlex.join(map(str, args)), flush=True)
    subprocess.run(args, cwd=cwd, check=True, env=env)


def ask(prompt):
    if not sys.stdin.isatty():
        raise Stop("An interactive terminal is required for this step.")
    return input(prompt).strip()


def approve(action):
    if ask(action + " [y/N] ").lower() not in ("y", "yes"):
        raise Stop("Cancelled.")


def engine():
    return "docker" if MAC else os.environ.get("KAS_CONTAINER_ENGINE", "docker")


def ready(tool):
    return bool(shutil.which(tool)) and subprocess.run(
        [tool, "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    ).returncode == 0


def requirements(flash=False):
    if flash:
        return [] if shutil.which("flashthing-cli") else ["flashthing-cli"]
    tools = ["git", "just", "kas-container", engine()]
    if MAC:
        tools.append("grealpath")
    return [tool for tool in tools if not shutil.which(tool)]


def install(missing):
    packages = []
    commands = []
    kas = "kas-container" in missing
    flasher = "flashthing-cli" in missing
    for tool in missing:
        if tool == "kas-container":
            if not shutil.which("pipx"):
                packages.append("pipx")
        elif tool == "flashthing-cli":
            if not shutil.which("cargo"):
                packages.append("rust" if MAC else "cargo")
            packages.extend(["libusb", "pkgconf"] if MAC else
                            ["libusb-1.0-0-dev", "pkg-config", "build-essential"])
        elif tool == "docker" and MAC:
            commands.append(["brew", "install", "--cask", "docker-desktop"])
        else:
            packages.append({"grealpath": "coreutils", "docker": "docker.io"}.get(tool, tool))
    if MAC:
        if (packages or commands) and not shutil.which("brew"):
            raise Stop("Install Homebrew from https://brew.sh and rerun Dashie.")
        if packages:
            commands.insert(0, ["brew", "install", *packages])
    elif packages:
        if not shutil.which("apt-get"):
            raise Stop("Install these dependencies manually and retry: " + ", ".join(missing))
        prefix = [] if os.geteuid() == 0 else ["sudo"]
        commands.extend([prefix + ["apt-get", "update"], prefix + ["apt-get", "install", *packages]])
    if kas:
        commands.append(["pipx", "install", "kas==5.5"])
    if flasher:
        commands.append(["cargo", "install", "--locked", "flashthing-cli"])
    print("Proposed installation commands")
    for cmd in commands:
        print(" ", shlex.join(cmd))
    approve("Install these dependencies?")
    for cmd in commands:
        run(*cmd)


def start_desktop():
    approve("Start Docker Desktop? Complete any first-run prompts in Docker.")
    run("open", "-a", "Docker")
    for _ in range(60):
        time.sleep(2)
        if ready("docker"):
            return
    raise Stop("Docker is still unreachable. Check 'docker context show', DOCKER_HOST "
               "and 'docker info' in this terminal.")


def dependencies(flash=False, inspect=False):
    if engine() not in ("docker", "podman"):
        raise Stop("Choose docker or podman for KAS_CONTAINER_ENGINE.")
    missing = requirements(flash)
    if missing:
        print("Missing tools:", ", ".join(missing))
        if inspect:
            raise Stop("Run ./dashie deps" + (" --flash" if flash else "") + " to install.")
        install(missing)
        remaining = requirements(flash)
        if remaining:
            raise Stop("Still unavailable on PATH: " + ", ".join(remaining))
    if flash:
        print("FlashThing CLI found.")
        return
    if not ready(engine()):
        if MAC and not inspect:
            start_desktop()
        else:
            raise Stop(f"Check '{engine()} info' as your current user before building.")
    print("Build tools and container engine ready.")


def sync_input(src, dst):
    """Mirror a generated build input without touching unchanged recipe files."""
    if dst.is_symlink():
        dst.unlink()
    if src.is_dir():
        if dst.is_file():
            dst.unlink()
        dst.mkdir(exist_ok=True)
        inputs = {p.name: p for p in src.iterdir() if p.name != "__pycache__"}
        for old in dst.iterdir():
            if old.name not in inputs:
                if old.is_symlink() or not old.is_dir():
                    old.unlink()
                else:
                    shutil.rmtree(old)
        for name, child in inputs.items():
            sync_input(child, dst / name)
    else:
        if dst.is_dir():
            shutil.rmtree(dst)
        if (dst.is_file() and src.stat().st_mode == dst.stat().st_mode
                and src.read_bytes() == dst.read_bytes()):
            return
        shutil.copy(src, dst)


def prepare(release=False):
    profile = "yocto" if release else os.environ.get("DASHIE_SSTATE", "bridgething")
    if profile not in ("yocto", "bridgething", "local"):
        raise Stop("DASHIE_SSTATE must be yocto, bridgething or local.")
    if not shutil.which("git"):
        raise Stop("Git is required. Run ./dashie deps.")
    if not (BSP / ".git").is_dir():
        run("git", "init", "-q", BSP)
    rev = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"],
                         cwd=BSP, stdout=subprocess.PIPE, text=True)
    if rev.returncode:
        run("git", "fetch", "--depth", "1",
            "https://github.com/JoeyEamigh/yocto-superbird.git", PIN, cwd=BSP)
        run("git", "checkout", "--detach", PIN, cwd=BSP)
    elif rev.stdout.strip() != PIN or subprocess.run(
            ["git", "diff", "--quiet", "HEAD"], cwd=BSP).returncode:
        raise Stop("Unexpected BSP checkout. Move .build/superbird aside and retry.")
    for name in ("meta-dashie", "kas/dashie.yml", "kas/dashie-lowmem.yml"):
        sync_input(ROOT / "image" / name, BSP / name)
    sync_input(ROOT / "image/kas/sstate" / (profile + ".yml"), BSP / "kas/dashie-sstate.yml")
    if release:
        sync_input(ROOT / "image/kas/release.yml", BSP / "kas/dashie-release.yml")
    print("Prepared Dashie on", PIN)
    print("Shared state profile:", profile, flush=True)


def build_dir():
    build = BSP / "build"
    if not MAC and os.environ.get("YOCTO_BUILD_DIR"):
        build = BSP / os.environ["YOCTO_BUILD_DIR"]
    return build


def clean(full, dry_run, local_only=False):
    if build_dir() != BSP / "build":
        raise Stop("Custom YOCTO_BUILD_DIR detected. Clean that directory manually.")
    base = BSP.parent
    targets = [BSP / ("build" if full else "build/tmp"), base / "local-build.json"]
    if not full:
        targets.append(BSP / "build/release/tmp")
    if full:
        targets.extend(BSP / name for name in ("sources", "ccache", "ci-cache", "ci-snapshot"))
        targets.extend([base / "releases", base / "tools"])

    def check_paths():
        for path in targets:
            candidate = base
            for part in ("", *path.relative_to(base).parts):
                candidate = candidate / part
                if candidate.is_symlink() or candidate.is_mount():
                    raise Stop(f"Refusing to clean through a symlink or mount point at {candidate}")

    check_paths()
    paths = [path for path in targets if path.exists()]
    action = "Would remove" if dry_run else "Remove"
    volume = "carthing-yocto"
    docker = None
    if MAC and not local_only and not ready("docker"):
        print(f"Cannot reach Docker. Volume {volume} has not been checked. "
              "Use --local-only to leave Docker data untouched.", file=sys.stderr)
        if dry_run:
            local_only = True
        elif not shutil.which("docker"):
            raise Stop("Docker CLI is missing. Check your PATH or use --local-only.")
        else:
            start_desktop()
    if MAC and not local_only:
        try:
            context = subprocess.check_output(["docker", "context", "show"], text=True).strip()
            volumes = subprocess.check_output(["docker", "volume", "ls", "--format", "{{.Name}}"],
                                              text=True).splitlines()
        except (OSError, subprocess.CalledProcessError) as exc:
            raise Stop("Could not check the build volume. Start Docker Desktop and retry.") from exc
        if volume in volumes:
            scope = "entire volume" if full else "/build/build/tmp and /build/build/release/tmp"
            print(f"{action} {scope} from Docker volume {volume} ({context}, shared across checkouts).")
            if full:
                docker = ["docker", "volume", "rm", volume]
            else:
                docker = ["docker", "run", "--rm", "--network", "none", "--mount",
                          f"type=volume,src={volume},dst=/build,volume-nocopy",
                          "alpine", "sh", "-ec", "test ! -L /build/build && test ! -L /build/build/release && "
                          "rm -rf /build/build/release/tmp /build/build/tmp"]
    for path in paths:
        print(action, path)
    if not paths and not docker:
        print("Nothing to clean locally." if local_only else "Nothing to clean.")
        return
    if dry_run:
        return
    approve("Remove the listed build data? Any unfinished build progress will be lost.")
    check_paths()
    if docker:
        if subprocess.check_output(["docker", "context", "show"], text=True).strip() != context:
            raise Stop("Docker context changed during confirmation. Retry cleanup.")
        if subprocess.check_output(["docker", "ps", "-aq", "--filter", f"volume={volume}"], text=True).strip():
            raise Stop(f"Docker volume {volume} is in use. Stop the build and retry.")
        run(*docker)
    for path in paths:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    print("Cleanup complete.")


def build_report(script_name, release, *options):
    folder = "release" if release else ""
    args = ["sh", "-s", "--", str(build_dir() / folder)]
    if MAC:
        subprocess.run(["docker", "volume", "inspect", "carthing-yocto"],
                       stdout=subprocess.DEVNULL, check=True)
        args = ["docker", "run", "--rm", "-i", "--network", "none",
                "--mount", "type=volume,src=carthing-yocto,dst=/build,readonly,volume-nocopy",
                "alpine", "sh", "-s", "--", str(Path("/build/build") / folder)]
    args.extend(options)
    with (ROOT / "image" / script_name).open("rb") as script:
        subprocess.run(args, stdin=script, check=True)


def logs(latest, full, previous=False, tasks=False, release=False):
    selection = "previous" if previous else "latest" if latest else "failed"
    view = "tasks" if tasks else "full" if full else "summary"
    build_report("build_logs.sh", release, selection, view)


def archive(release=False):
    base = build_dir() / "release" if release else build_dir()
    return base / "tmp/deploy/images/superbird" / ARCHIVE


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise Stop("Duplicate key in installer metadata.")
    return obj


def verify(path=None, expected=None):
    path = path or archive()
    if not path.is_file():
        option = " --release" if path == archive(release=True) else ""
        raise Stop(f"Missing {path}. Run ./dashie build{option}.")
    if path.resolve().parent != path.parent.resolve():
        raise Stop("Installer link points outside the image directory.")
    boot = {"filePath": "superbird-boot.bin"}
    steps = [
        {"type": "bulkcmd", "value": "amlmmc key"},
        {"type": "writeBootPartition", "value": {"hwpart": 1, "data": boot}},
        {"type": "writeBootPartition", "value": {"hwpart": 2, "data": boot}},
        {"type": "writeUserArea", "value": {"lba": 0, "data": {"filePath": "superbird.wic"},
                                             "sparse": True}},
    ]
    print("Checking installer", path, flush=True)
    checksum = digest(path)
    if expected is not None and checksum != expected:
        raise Stop("Release SHA-256 mismatch. The download was discarded.")
    with zipfile.ZipFile(path) as z:
        if sorted(z.namelist()) != ["meta.json", "superbird-boot.bin", "superbird.wic"]:
            raise Stop("Unexpected archive contents.")
        if any(not item.file_size for item in z.infolist()) or z.getinfo("meta.json").file_size > 65536:
            raise Stop("Invalid payload or metadata size.")
        meta = json.loads(z.read("meta.json"), object_pairs_hook=unique_object)
        # Python equality treats True, 1 and 1.0 alike. The flasher expects
        # distinct JSON types for partition indexes and the sparse flag.
        if (not isinstance(meta, dict) or meta.get("name") != "dashie-image"
                or type(meta.get("metadataVersion")) is not int or meta["metadataVersion"] != 2
                or json.dumps(meta.get("steps"), sort_keys=True) != json.dumps(steps, sort_keys=True)):
            raise Stop("Unexpected image identity or flash instructions.")
        with z.open("superbird.wic") as image:
            firmware.slot(image)
        if z.testzip():
            raise Stop("Installer CRC check failed.")
    print("SHA-256", checksum)
    return path, checksum


def build(release=False):
    if release:
        if build_dir() != BSP / "build":
            raise Stop("Unset YOCTO_BUILD_DIR for the isolated release build.")
        releases.RECEIPT.unlink(missing_ok=True)
        commit = releases.clean_commit()
    prepare(release=release)
    env = os.environ.copy()
    # The pinned Justfile appends its own 10 x 10 profile for any nonempty
    # YOCTO_LOWMEM. Select our profile instead and keep the same build tree.
    lowmem = bool(env.pop("YOCTO_LOWMEM", "1" if MAC else ""))
    if MAC:
        env["KAS_CONTAINER_ENGINE"] = "docker"
        run("just", "macos-setup", cwd=BSP, env=env)
    if lowmem:
        print("Low-memory build: 3 tasks, 1 compile at a time, up to 4 jobs (2 for heavy recipes).")
    target = "dashie-lowmem" if lowmem else "dashie"
    try:
        if release:
            for name in ("KAS_BUILD_DIR", "KAS_WORK_DIR", "SSTATE_DIR", "SSTATE_MIRRORS", "DL_DIR",
                         "BB_HASHSERVE", "BB_HASHSERVE_DB_DIR", "BB_HASHSERVE_UPSTREAM", "DASHIE_SSTATE"):
                env.pop(name, None)
            env["KAS_CONTAINER_ENGINE"] = engine()
        if MAC or release:
            # Bypass the upstream Mac recipe's full deploy sync. Only the ZIP is needed.
            cmd = ["kas-container"]
            if MAC:
                env.pop("KAS_BUILD_DIR", None)
                env["PATH"] = str(BSP / "scripts/macos-shims") + os.pathsep + env["PATH"]
                cmd.extend(["--runtime-args", "-e KAS_DOCKER_ROOTLESS=1 -e KAS_BUILD_DIR=/build/build "
                            "-v carthing-yocto:/build"])
            profile = f"kas/{target}.yml" + (":kas/dashie-release.yml" if release else "")
            run(*cmd, "build", profile, cwd=BSP, env=env)
        else:
            run("just", "build", target, cwd=BSP, env=env)
    except subprocess.CalledProcessError:
        option = " --release" if release else ""
        print(f"Inspect BitBake errors with ./dashie logs{option} --tasks.", file=sys.stderr)
        raise
    if MAC:
        out = archive(release=release)
        out.parent.mkdir(parents=True, exist_ok=True)
        source = Path("/build/build") / out.relative_to(build_dir())
        run("docker", "run", "--rm", "--network", "none", "-v", "carthing-yocto:/build:ro",
            "-v", f"{out.parent}:/out", "alpine", "cp", "-L", str(source), "/out/")
    result = verify(archive(release))
    if release:
        releases.record_build(commit, result[1])
    return result


def usb_targets():
    if MAC:
        tree = plistlib.loads(subprocess.check_output(["ioreg", "-a", "-p", "IOUSB", "-l"]))
        stack = tree if isinstance(tree, list) else [tree]
        while stack:
            node = stack.pop()
            stack.extend(node.get("IORegistryEntryChildren", []))
            if (node.get("idVendor"), node.get("idProduct")) == firmware.DEFAULT.usb_id:
                yield f"USB port {node['locationID']:08x}", node.get("USB Product Name")
    else:
        for vendor in Path("/sys/bus/usb/devices").glob("*/idVendor"):
            device = vendor.parent
            if (int(vendor.read_text(), 16), int((device / "idProduct").read_text(), 16)) == firmware.DEFAULT.usb_id:
                product = device / "product"
                yield device.name, product.read_text().strip() if product.exists() else None


def backup_usb():
    dependencies(flash=True)
    BSP.parent.mkdir(parents=True, exist_ok=True)
    print("Connect only the Car Thing, holding buttons 1 and 4. This experimental reader")
    print("supports the 3,959,422,976-byte user area only. It is not a complete recovery backup.")
    recovery.recover(BSP, approve, target)


def target(recovery=False):
    devices = list(usb_targets())
    if len(devices) != 1 or (not recovery and devices[0][1] != "GX-CHIP"):
        raise Stop("Expected exactly one GX-CHIP recovery device (1b8e:c003).")
    return devices[0][0]


def personalize(verified):
    source, checksum = verified
    patch = firmware.load(BSP)
    if digest(source) != checksum:
        raise Stop("Generic installer changed. Verify it again.")
    dest = BSP.parent / "private" / firmware.DEFAULT.name / "dashie-local.zip"
    firmware.personalize(source, dest, patch)
    if digest(source) != checksum:
        raise Stop("Generic installer changed while preparing the local copy.")
    print("Private installer (do not upload):", dest)
    return dest, digest(dest)


def prepare_user_area(generic_sha256, boot_sha256):
    """Prepare a private, non-sparse retry after independent boot readback."""
    source, _ = verify(expected=generic_sha256)
    folder = BSP.parent / "private" / firmware.DEFAULT.name
    private = folder / "dashie-local.zip"
    dest = folder / "dashie-user-area.zip"
    patch = firmware.load(BSP)
    name = "superbird.wic"
    boot = "superbird-boot.bin"
    with zipfile.ZipFile(source) as base, zipfile.ZipFile(private) as local:
        if sorted(local.namelist()) != sorted(base.namelist()) or local.read("meta.json") != base.read("meta.json"):
            raise Stop("Private installer does not match this build.")
        size = base.getinfo(name).file_size
        if size % 512 or size > firmware.DEFAULT.user_bytes or local.getinfo(name).file_size != size:
            raise Stop("Unexpected user image size.")
        if base.getinfo(boot).file_size != 2 << 20 or local.getinfo(boot).file_size != 2 << 20:
            raise Stop("Expected a 2 MiB Car Thing boot payload.")
        payload = base.read(boot)
        if hashlib.sha256(payload).hexdigest() != boot_sha256 or local.read(boot) != payload:
            raise Stop("Boot payload does not match the supplied boot readback.")
        meta = json.loads(base.read("meta.json"))
        step = meta["steps"][-1]
        step["value"]["sparse"] = False
        header = json.dumps(dict(metadataVersion=2, name="dashie-user-area", version=meta.get("version", "recovery"),
                                 description="Dashie user area only", steps=[step])).encode()
        with base.open(name) as image:
            offset = firmware.slot(image)
        with local.open(name) as image:
            if firmware.slot(image, patch) != offset:
                raise Stop("Firmware slot changed.")
        print(f"Checking {size} bytes against the original image and verified firmware...", flush=True)
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            candidate = Path(temp) / dest.name
            expected = hashlib.sha256()
            with zipfile.ZipFile(candidate, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as out:
                candidate.chmod(0o600)
                out.writestr("meta.json", header)
                with base.open(name) as raw, local.open(name) as actual, out.open(name, "w", force_zip64=True) as dst:
                    # The slot sits in the first 16 MiB. Compare the patched prefix,
                    # then compare all remaining bytes block by block.
                    prefix = raw.read(offset)
                    raw.read(len(patch))
                    block = prefix + patch
                    while block:
                        if actual.read(len(block)) != block:
                            raise Stop("Private image differs outside the verified patch.")
                        expected.update(block)
                        dst.write(block)
                        block = raw.read(firmware.CHUNK)
                    if actual.tell() != size:
                        raise Stop("Truncated private image.")
            with zipfile.ZipFile(candidate) as check:
                if check.namelist() != ["meta.json", name] or check.read("meta.json") != header:
                    raise Stop("Invalid retry archive.")
                written = hashlib.sha256()
                with check.open(name) as stream:
                    for block in iter(lambda: stream.read(firmware.CHUNK), b""):
                        written.update(block)
                if written.digest() != expected.digest():
                    raise Stop("Retry image verification failed.")
            candidate.replace(dest)
    print("Private ZIP prepared. No device was accessed.", dest)
    print("WIC SHA-256", expected.hexdigest())
    print("ZIP SHA-256", digest(dest))


def flash(verified=None):
    if not FLASH_VALIDATED:
        raise Stop(HOLD)
    generic = verified or verify()
    if not firmware.cached_path(BSP).exists():
        source = ask("Path to your eMMC backup or .hcd (Enter to back up over USB): ")
        if source:
            firmware.recover(BSP, source, None)
        else:
            backup_usb()
            print("Disconnect and reconnect the Car Thing in recovery mode before flashing.")
    path, checksum = personalize(generic)
    dependencies(flash=True)
    print("Disconnect other recovery devices. Hold buttons 1 and 4 while connecting the Car Thing.")
    ask("Press Enter when connected. ")
    port = target()
    print(f"Recovery device on {port}. Verify this is the intended Car Thing.")
    print(f"Writing {path.name} (SHA-256 {checksum}) will erase user storage and overwrite boot0 and boot1.")
    print("Continue only with a tested recovery path and complete backups.")
    if ask("Type FLASH to erase and install Dashie, or press Enter to cancel. ") != "FLASH":
        raise Stop("Flash cancelled.")
    if digest(path) != checksum or target() != port:
        raise Stop("Installer or device changed. Flash cancelled.")
    # FlashThing 0.6 can log a failed flash and still return exit status 0.
    result = subprocess.run(["flashthing-cli", path], env=dict(os.environ, RUST_LOG="info"),
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(result.stdout)
    if result.returncode or "ERROR" in result.stdout or "done!" not in result.stdout:
        raise Stop("FlashThing did not confirm success. Stop and inspect the device.")


def find_release(tag=None, guided=False):
    client = releases.GitHub()
    try:
        release = client.find(tag)
    except releases.AccessError:
        if not guided or client.use_gh:
            raise
        if ask("Private or inaccessible repository. Sign in with GitHub CLI? [y/N] ").lower() not in ("yes", "y"):
            raise
        if not shutil.which("gh"):
            install(["gh"])
        run("gh", "auth", "login", "--hostname", "github.com")
        client = releases.GitHub()
        release = client.find(tag)
    return client, release


def guided(url, source=False, tag=None):
    print("Dashie • Home Assistant check, image verification and USB installation")
    if not FLASH_VALIDATED:
        print("Hardware testing is pending. This run will stop before flashing.")
    release = None
    if not source:
        try:
            client, release = find_release(tag, guided=True)
        except (releases.ReleaseError, OSError, subprocess.CalledProcessError) as exc:
            if tag:
                raise
            print("Release lookup failed.", exc)
        else:
            if not release:
                print("No stable release is available yet.")
        if not release:
            approve("Build locally instead? This downloads build tools and can take hours.")
    if not release:
        dependencies()
    action = "download" if release else "build"
    while True:
        try:
            setup_pc.check(url)
            break
        except (PermissionError, FileNotFoundError):
            raise
        except (OSError, ValueError, http.client.HTTPException) as exc:
            print(f"Home Assistant check failed ({exc}).")
            url = ask(f"Enter another full URL, or press Enter to {action} only. ")
            if not url:
                break
    result = client.download(release, verify) if release else build()
    if not FLASH_VALIDATED:
        if url and firmware.cached_path(BSP).exists():
            personalize(result)
        else:
            print("To prepare a private ZIP, import your patch with ./dashie firmware FILE "
                  "and run ./dashie personalize " + shlex.quote(str(result[0])))
        print(HOLD)
        return
    if url:
        flash(result)
        print("Wait for the Dashie address screen. Keep the USB data cable connected.")
        port = ask("Dashie Setup serial port (Enter to configure on the touchscreen instead): ")
        if port:
            setup_pc.setup(port)


def main():
    parser = argparse.ArgumentParser(prog="./dashie", description="No arguments starts guided setup.")
    commands = parser.add_subparsers(dest="command")
    for name, help_text in [("run", "guided setup"), ("check", "check Home Assistant from this computer")]:
        command = commands.add_parser(name, help=help_text)
        command.add_argument("url", nargs="?", default=setup_pc.DEFAULT_URL)
        if name == "run":
            choice = command.add_mutually_exclusive_group()
            choice.add_argument("--source", action="store_true", help="skip GitHub and compile locally")
            choice.add_argument("--tag", help="use a specific published version, including a prerelease")
    download = commands.add_parser("download", help="download and verify a release without building")
    download.add_argument("tag", nargs="?", help="defaults to the latest stable version")
    release = commands.add_parser("release", help="upload a GitHub draft (currently on hold)")
    release.add_argument("tag", help="new version, e.g. v0.1.0")
    release.add_argument("--publish", action="store_true", help="publish immediately instead of drafting")
    release.add_argument("--prerelease", action="store_true", help="exclude from stable downloads")
    for name, help_text in [("doctor", "inspect dependencies"), ("deps", "offer to install dependencies")]:
        commands.add_parser(name, help=help_text).add_argument("--flash", action="store_true",
                                                               help="check flash tools only")
    fw = commands.add_parser("firmware", help="recover Bluetooth firmware from a backup or SSH device")
    source = fw.add_mutually_exclusive_group(required=True)
    source.add_argument("source", nargs="?", metavar="FILE", help="raw eMMC backup, partition dump or .hcd")
    source.add_argument("--ssh", metavar="USER@HOST", help="read from an already running Car Thing")
    source.add_argument("--usb", action="store_true", help="back up the Car Thing user area in recovery mode")
    commands.add_parser("personalize", help="prepare a private installer without flashing").add_argument(
        "archive", nargs="?", type=Path, help="generic release ZIP (default: local build)")
    area = commands.add_parser("user-area", help="prepare a private user-area-only recovery ZIP offline")
    area.add_argument("--generic-sha256", required=True, help="original generic installer SHA-256")
    area.add_argument("--boot-sha256", required=True, help="matching SHA-256 read back from both boot partitions")
    commands.add_parser("prepare", help="prepare the pinned board sources")
    compile_cmd = commands.add_parser("build", help="check tools, compile and verify the image")
    compile_cmd.add_argument("--release", action="store_true", help="use isolated caches and only the Yocto mirror")
    cleanup = commands.add_parser("clean", help="remove build outputs and logs after confirmation",
                                  allow_abbrev=False)
    cleanup.add_argument("--all", action="store_true", help="also remove caches, layer clones and the Mac build volume")
    cleanup.add_argument("--local-only", action="store_true", help="skip Docker and clean only checkout files")
    cleanup.add_argument("--dry-run", action="store_true", help="list what would be removed without deleting anything")
    stats = commands.add_parser("stats", help="show slow tasks, child memory use and cache restores")
    stats.add_argument("recipe", nargs="?", default="", help="filter by recipe name fragment, e.g. gtk+3")
    scope = stats.add_mutually_exclusive_group()
    scope.add_argument("--cache", action="store_true", help="audit compiles and cache restores across recorded runs")
    scope.add_argument("--previous", action="store_true", help="show the preceding build")
    stats.add_argument("--release", action="store_true", help="inspect the isolated local release build")
    log = commands.add_parser("logs", help="read the last BitBake log with errors")
    log.add_argument("--release", action="store_true", help="inspect the isolated local release build")
    selection = log.add_mutually_exclusive_group()
    selection.add_argument("--previous", action="store_true", help="show the second newest log with errors")
    selection.add_argument("--latest", action="store_true", help="show the newest run even if still building")
    view = log.add_mutually_exclusive_group()
    view.add_argument("--tasks", action="store_true", help="extract diagnostics from failed task logs")
    view.add_argument("--full", action="store_true", help="print the entire BitBake console log")
    commands.add_parser("verify", help="check the local installer ZIP").add_argument(
        "--release", action="store_true", help="check the isolated local release build")
    commands.add_parser("flash", help="install the verified image (currently on hold)")
    commands.add_parser("setup", help="send the checked URL to Dashie").add_argument("port")
    args = parser.parse_args(sys.argv[1:] or ["run"])
    if args.command in ("run", "build", "prepare", "clean", "user-area"):
        with (ROOT / "dashie").open("rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Stop("Another setup, build or cleanup is running in this checkout.")
            dispatch(args)
    else:
        dispatch(args)


def dispatch(args):
    if args.command == "clean":
        clean(args.all, args.dry_run, args.local_only)
    elif args.command == "run":
        guided(args.url, args.source, args.tag)
    elif args.command == "download":
        client, release = find_release(args.tag, guided=True)
        if not release:
            raise Stop("No stable release is available. Use ./dashie build to compile locally.")
        client.download(release, verify)
    elif args.command == "verify":
        verify(archive(args.release))
    elif args.command == "release":
        releases.require_distribution()
        releases.publish(args.tag, verify(archive(release=True)), approve, run, args.publish, args.prerelease)
    elif args.command == "check":
        setup_pc.check(args.url)
        print("After flashing, run ./dashie setup PORT on the address screen.")
    elif args.command == "setup":
        setup_pc.setup(args.port)
    elif args.command in ("doctor", "deps"):
        dependencies(args.flash, inspect=args.command == "doctor")
    elif args.command == "firmware":
        if args.usb:
            backup_usb()
        else:
            firmware.recover(BSP, args.source, args.ssh)
    elif args.command == "personalize":
        personalize(verify(args.archive))
    elif args.command == "user-area":
        prepare_user_area(args.generic_sha256, args.boot_sha256)
    elif args.command == "stats":
        selection = "cache" if args.cache else "previous" if args.previous else "latest"
        build_report("build_stats.sh", args.release, selection, args.recipe)
    elif args.command == "logs":
        logs(args.latest, args.full, args.previous, args.tasks, args.release)
    elif args.command == "build":
        dependencies()
        build(args.release)
    else:
        {"prepare": prepare, "flash": flash}[args.command]()


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("Cancelled.")
    except (Stop, releases.ReleaseError, OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile,
            http.client.HTTPException, termios.error) as exc:
        sys.exit(f"Dashie stopped. {exc}")

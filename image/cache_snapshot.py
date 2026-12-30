"""Stage reusable Yocto files for Actions without copying or deleting build data."""
import os
from pathlib import Path

MIB = 1024 * 1024
# Leave room for a second generation and archive overhead under the default quota.
BUDGETS = {"sstate": 2560 * MIB, "downloads": 768 * MIB, "ccache": 768 * MIB}


def candidates(folder):
    if folder.name == "downloads":
        # Top-level tarballs only. Skip Git working directories, locks, and
        # partial downloads. Let BitBake recheck the sources on restore.
        for marker in folder.glob("*.done"):
            source = marker.with_suffix("")
            if not marker.is_symlink() and source.is_file() and not source.is_symlink():
                yield (source,)
    elif folder.name == "sstate":
        for package in folder.rglob("*.tar.zst"):
            info = package.with_name(package.name + ".siginfo")
            if all(f.is_file() and not f.is_symlink() for f in (package, info)):
                yield package, info
    else:
        for f in folder.rglob("*"):
            if f.name.endswith(("M", "R")) and f.is_file() and not f.is_symlink():
                yield (f,)


def snapshot(root, dest, budgets=BUDGETS):
    dest.mkdir()
    for name, limit in budgets.items():
        source = root / name
        if source.is_symlink() or not source.is_dir():
            continue
        used = 0
        # Favor expensive compiler/browser tasks, then recently used results.
        def priority(files):
            path = str(files[0])
            expensive = any(word in path for word in ("chromium", "rust-native", "llvm", "gcc-cross"))
            return expensive, files[0].stat().st_mtime

        for group in sorted(candidates(source), key=priority, reverse=True):
            size = sum(f.stat().st_size + 1024 for f in group)
            if used + size > limit:
                continue
            for f in group:
                out = dest / f.relative_to(root)
                out.parent.mkdir(parents=True, exist_ok=True)
                os.link(f, out)
            used += size
        print(f"{name}: staged {used / MIB:.1f} MiB")


if __name__ == "__main__":
    bsp = Path(".build/superbird")
    snapshot(bsp / "ci-cache", bsp / "ci-snapshot")

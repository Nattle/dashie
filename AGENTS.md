# Working on Dashie

Dashie targets Spotify Car Thing. The device connects to Home Assistant over Bluetooth Classic PAN. The flashing computer is only needed for installation and optional setup. Keep the dashboard URL configurable and the runtime independent of a laptop or VM.

## Where to make changes

- `dashie` starts the host CLI in `image/installer.py`. Keep the wrapper POSIX-compatible and host code compatible with Python 3.9 or later on macOS and Linux.
- `image/setup_pc.py` handles dashboard checks and setup handoff. `image/recovery.py` and `image/firmware.py` handle backups and private personalization. `image/releases.py` handles release downloads and uploads.
- Edit Yocto recipes and device code in `image/meta-dashie/` and build profiles in `image/kas/`. Preparation copies these into the pinned board checkout under `.build/superbird/`. Changes there can be overwritten.
- Update the README when changing commands. Record hardware results and remaining validation steps in [HANDOFF.md](HANDOFF.md).

## Device and release boundaries

Keep generic builds free of the owner’s Bluetooth patch. Backups, extracted firmware, personalized ZIPs, credentials and local network details stay private. Check the staged diff for accidental captures.

Read the validation checklist before changing the flash or distribution holds. `FLASH_VALIDATED` and `DISTRIBUTION_CLEARED` cover separate decisions. Build success alone cannot establish safe device recovery or redistribution rights.

## Local checks

```sh
sh -n dashie
./dashie --help
python3 -B -m unittest discover -s image/tests -p test_installer.py
python3 -B -m unittest discover -s image/tests -p test_releases.py
git diff --check
```

For the full suite, run `python3 -B -m unittest discover -s image/tests -v` with GTK 3, PyGObject, Python D-Bus bindings and a display available. Use disposable directories and mocked Docker and USB calls for destructive paths. Preview cleanup with `./dashie clean --all --dry-run`. Preserve the existing build tree when diagnosing failures with `./dashie logs --tasks`.

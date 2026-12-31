<img src="artwork/dashie.svg" alt="Dashie logo" width="112">

# Dashie

Dashie aims to turn a Spotify Car Thing into a touchscreen for your local Home Assistant dashboard. The intended setup is a single generic image, a Bluetooth pairing prompt and the usual Home Assistant sign-in. After first-boot setup, USB supplies power only.

**Experimental.** There is no validated flashable release yet. Generic builds omit the Car Thing Bluetooth patch. [Personalize a private copy](#recover-the-car-thing-bluetooth-firmware) before hardware testing. The installer stops before writing to a device. See the [hardware validation checklist](HANDOFF.md) for the current test coverage and remaining work.

## Guided setup

On macOS or Linux, clone this repository and run the guided installer.

```sh
git clone https://github.com/Nattle/dashie.git
cd dashie
./dashie
```

**Keep the Car Thing disconnected for now.** While hardware testing is pending, the guided run ends after image verification and local personalization when a patch is cached. The separate flash command is also disabled. No command-line flag or environment variable lifts this hold.

1. Dashie checks the checkout's GitHub `origin` for the latest stable release. For private repositories, use GitHub CLI with access to the repo. Public releases also work without an account. If no stable release is available, Dashie asks before starting a local build.
2. The PC checks the Home Assistant address. Use `./dashie run https://ha.example.org/lovelace/kitchen` to supply a custom URL. On failure, enter another URL or press Enter to get the image only.
3. With a release, Dashie fetches the checksum and installer, checks the SHA-256 digest, ZIP contents, write instructions and CRCs, and caches the verified ZIP in `.build/releases/<owner>/<repo>/<tag>/`. It skips the build dependencies entirely. A failed integrity check stops installation. The checksum detects corruption. Only use a repository you trust.
4. For a source build, Dashie offers to install missing tools and then compiles the pinned sources. Leave plenty of time and disk space for Chromium. See [Build from a checkout](#build-from-a-checkout).

5. If you supplied a reachable dashboard and already imported the Bluetooth firmware, Dashie creates a private installer on this computer. Otherwise it prints the command to prepare one later.

After hardware validation, the intended next step is a separate flash prompt. It requires one recovery device and the exact word `FLASH`, then rechecks the device port and ZIP digest before running FlashThing. Approving dependencies never authorizes a device write. A successful guided flash will prompt for the setup serial port.

### Individual commands

| Command | Action |
| --- | --- |
| `./dashie download [TAG]` | Download and verify a published release without building or checking Home Assistant |
| `./dashie run --tag v0.1.0-rc.1` | Run setup with a specific release, including a prerelease |
| `./dashie run --source` | Skip GitHub release discovery and build locally |
| `./dashie release TAG` | Reserved for release uploads after firmware clearance |
| `./dashie doctor` | Check build tools and the container engine without installing anything |
| `./dashie deps` | Check dependencies and offer installation |
| `./dashie doctor --flash` or `./dashie deps --flash` | Check or provision the flash utility separately, without accessing the device |
| `./dashie check [URL]` | Check and save the dashboard address |
| `./dashie firmware --usb` | Experimental recovery-mode user-area backup and Bluetooth patch extraction |
| `./dashie user-area --generic-sha256 HASH --boot-sha256 HASH` | Prepare a private user-area-only ZIP offline for interrupted-flash testing |
| `./dashie personalize [ZIP]` | Make a private installer from a generic ZIP or the latest local build |
| `./dashie firmware FILE` | Recover and verify the Bluetooth patch from a private backup |
| `./dashie firmware --ssh USER@HOST` | Read the patch from an existing SSH session target |
| `./dashie prepare` | Fetch the board support and copy the Dashie layer |
| `./dashie stats [RECIPE]` | Show task timings, memory use and cache restores for the most recent build |
| `./dashie logs [options]` | Read saved BitBake output without starting another build |
| `./dashie build` | Check dependencies, prepare, compile and verify without Home Assistant or USB |
| `./dashie clean [--all] [--dry-run] [--local-only]` | [Reclaim build space](#reclaim-build-space) or preview cleanup |
| `./dashie build --release` | Build a generic installer with isolated caches and only the Yocto shared-state mirror |
| `./dashie verify` | Inspect the existing full installer |
| `./dashie flash` | Reserved for installation after hardware validation |
| `./dashie setup PORT` | Hand off the saved URL to an already running Dashie setup screen |

## What you need at home

```mermaid
flowchart LR
    CT["Car Thing running Dashie"] <-->|Bluetooth Classic PAN| NAP["Network access point"]
    NAP <-->|Local network| HA["Home Assistant"]
```

**Home Assistant OS users** can try the experimental [Dashie PAN companion app](dashie-pan/DOCS.md). Add `https://github.com/Nattle/dashie` to the Home Assistant app store repositories, install **Dashie PAN**, start it and open the web UI. Choose **Pair a Dashie**, then **Find PAN** on the Car Thing. Confirm the same code on both screens. The host needs a local Bluetooth Classic adapter. For a missing radio in a VM, see [Proxmox Bluetooth troubleshooting](dashie-pan/DOCS.md#proxmox-bluetooth-troubleshooting). Physical pairing still needs validation.

If you already have a suitable Bluetooth network access point, you can keep it. The access point (NAP) is the other end of the Bluetooth link. It can run on the machine hosting Home Assistant. No laptop, VM, USB network, cloud account or dashboard relay is part of the runtime design. A Bluetooth adapter used for BLE sensors alone doesn't provide this service.

- The NAP must support pairing, offer IPv4 DHCP and give the device a route to the dashboard. Provide DNS for the dashboard name and reachable time synchronization, preferably via DHCP option 42. No internet route is required when those services are local.
- Dashie tries [Home Assistant's local address](https://www.home-assistant.io/getting-started/onboarding/) `http://homeassistant.local:8123` first, then `http://homeassistant.local` on port 80. For `.local`, the PAN must carry multicast DNS to Home Assistant. If your NAP routes between networks without forwarding mDNS, use a reachable LAN IP or DNS name.
- HTTP leaves login and session traffic unencrypted. Use it only on a trusted network. HTTPS requires a trusted certificate. Both schemes accept an optional port and dashboard path. Credentials, query strings and fragments are excluded.
- Configure the server-side NAP before pairing. Dashie does not install software on your Home Assistant server.

## Check on the flashing computer

On macOS or Linux with Python 3.9 or newer, run this to check the address separately. No device is needed for the check.

```sh
./dashie check
```

To override the defaults, pass the full URL, for example `./dashie check https://ha.example.org/lovelace/kitchen`. A custom address is checked as entered. Dashie never falls back from HTTPS to HTTP. The check sends an unauthenticated GET and accepts success, a redirect or a sign-in challenge (401). It checks reachability only. Verify the destination before signing in.

Only the successful address is saved in the ignored `.build/checked-url` file. A failed check clears that file. Keep the checkout through setup. The image stays generic.

## Post-flash handoff (experimental)

There is no validated flashing procedure yet. See the release checklist below. For a test device running this image, keep USB data connected until the handoff completes.

1. Wait for the address screen. Identify the **Dashie Setup** serial port that appeared on connection. On Linux look for `/dev/ttyACM*`, on macOS look for `/dev/cu.usbmodem*`.
2. Run `./dashie setup /dev/ttyACM0`, substituting that port. The PC checks for a Dashie reply before sending the saved URL. Verify the address on the touchscreen. You can also skip the PC transfer and accept or edit the prefilled address there.
3. Make your Bluetooth NAP discoverable and ready to pair. Tap **Find PAN** and select its name and Bluetooth address. Other Bluetooth Classic devices can appear too.
4. Compare the codes on both ends and accept only a match. Dashie checks the dashboard again over PAN. If it fails, check DHCP, mDNS and routing, or choose **Disconnect and edit settings**.
5. Once the dashboard responds, Dashie saves the settings and closes the setup serial port. Sign in on the device using a dedicated non-administrator account. No password or session token goes through the setup script.
6. At subsequent boots tap **Change settings** within six seconds to change the address or peer. Otherwise Dashie tries the saved connection. Changing settings preserves existing bonds and browser data. Don't hand the device to another person without clearing that data.

The [setup application](image/meta-dashie/recipes-core/dashie/files/dashie.py) saves the peer address and URL under `/var/lib/dashie`. BlueZ owns pairing keys. The browser owns the login session. The app keeps the [BlueZ Network1 client](https://bluez.readthedocs.io/en/latest/network-api/) alive while Chromium runs. A one-shot D-Bus command would release the interface on exit. When PAN drops, systemd restarts the session. The setup keyboard and Chromium's login keyboard are separate implementations.

## Build from a checkout

On Apple Silicon Macs, install [Homebrew](https://brew.sh) first. Dashie can install and start Docker Desktop. Complete any first-run prompts. On Linux, automatic installation uses APT where packages are available. Your user needs access to Docker or an existing Podman installation.

The build uses Git, Docker, just and kas-container. See the [pinned Superbird build prerequisites](https://github.com/JoeyEamigh/yocto-superbird/tree/6c72b0afe0c461f5e14b6256d949737f32d74055). The build can be large, especially Chromium.

```sh
./dashie prepare
./dashie build
```

Preparation fetches the pinned board support and copies [image/](image/) into the disposable `.build/superbird` workspace. Build also runs preparation. Make edits in this repository's image directory. No private files, device-specific IDs or dashboard settings are required. Neither command contacts a Car Thing.

On macOS, Dashie copies only the installer ZIP back to the checkout. Other deploy files stay in the Docker volume under `/build/build/tmp/deploy`.

macOS defaults to a [low-memory profile](image/kas/dashie-lowmem.yml) for Docker Desktop. BitBake schedules up to three tasks and runs one `do_compile` at a time. Most recipes can use four compiler jobs. Memory-intensive recipes including LLVM, Clang, Node.js, Rust and Chromium stay at two. When Linux pressure stall information is available, BitBake pauses scheduling new work if memory stalls exceed 10 ms per second. Running compiler jobs can still exhaust memory. On Linux, use `YOCTO_LOWMEM=1 ./dashie build` to opt in. An empty `YOCTO_LOWMEM` disables the profile. These settings do not impose a hard memory limit.

### Reuse precompiled tasks

`./dashie build` keeps existing build progress and checks the upstream Superbird project’s BridgeThing mirror and the [Yocto Project shared-state cache](https://docs.yoctoproject.org/6.0.4/brief-yoctoprojectqs/index.html) over HTTPS. BitBake uses a local hash equivalence database with BridgeThing as its upstream. The upstream matters because equivalent task hashes affect which artifacts BitBake requests for downstream recipes. It downloads the artifacts required by the build and builds missing tasks from source. Native tools such as LLVM and Node.js need artifacts compatible with the build container’s architecture. Cache coverage varies.

Use `./dashie logs --latest` to check the current run. In the `Sstate summary`, `Current` counts results already in the build tree. `Local` and `Mirrors` count matches for requested tasks, and `Missed` counts requests without a match. Mirror checks can take a few minutes before compilation starts.

| Command | Shared-state sources |
| --- | --- |
| `./dashie build` | Local cache, then BridgeThing and Yocto |
| `DASHIE_SSTATE=yocto ./dashie build` | Use the official Yocto hash service and mirror for missing tasks |
| `DASHIE_SSTATE=local ./dashie build` | Skip remote shared state and hash queries, useful if the service is blocked. Source downloads may still need network access. |

**Development builds trust both mirrors** to supply executable build tools and image components. This includes guided setup when it compiles from source. Set `DASHIE_SSTATE=yocto` before the first build to skip BridgeThing. Changing development profiles keeps cached files but can change task signatures. Let an active build finish. To retry with the former default hash service, use `DASHIE_SSTATE=yocto ./dashie build`. For an isolated Yocto-only build, use `./dashie build --release` even if you already built with BridgeThing.

### See where build time goes

Run these from another terminal during a build or after it finishes. On macOS, Dashie reads the Docker volume read-only.

```sh
./dashie stats
./dashie stats gtk+3
./dashie stats --previous
./dashie stats --cache
./dashie stats --cache linux-superbird
./dashie stats --release
```

The default report ranks the ten slowest completed tasks in the latest recorded run. An unfinished task has a start record without an end record, which can also happen after an interruption. A recipe fragment shows all matching task timings. For example, `gtk+3` matches the target library used by the setup screen and `gtk+3-native` used by build tools. Chromium also depends on GTK. A `do_compile` row means the compile task ran. A successful `_setscene` row means BitBake restored cached work. Tasks already current on disk may have no timing in this run.

The summary counts compile attempts and successful restores within the filter. Task times can overlap. RSS is peak child process memory in MiB for that task, so it can be much lower than total Docker memory use. The console cache summary and build totals cover the entire run when available.

Use `./dashie stats --cache` to check every recorded build in the same build directory for repeated work. Each row groups a recipe and version across runs, sorted by total compile seconds. `Passed`, `Failed` and `Unfinished` count compile attempts. `Outputs` counts successful sysroot, package, package writer and deploy restores. `Other` counts other restores such as license and QA tasks. `Restore_failed` counts failed restores. These records combine local and remote restores. A missing record can mean the task was already current. Multiple successful compiles merit investigation since a changed input or configuration can require a rebuild.

### Retry a failed build

Run `./dashie logs` to see the most recent BitBake console log containing errors, even during a retry. If none contains errors, it shows the newest run. The selected filename includes the timestamp. On macOS, Docker must be running. Dashie mounts the build volume read-only using Alpine.

```sh
./dashie logs
./dashie logs --tasks
./dashie logs --previous --tasks
./dashie logs --full > failed-build.log
./dashie logs --latest
```

Use `--tasks` to extract compiler and unpack errors from the individual task logs. Use `--previous` for the second newest run with errors when a retry has already failed. Older task logs may have been removed by a retry.

After fixing the cause, rerun `./dashie build`. Keep the Docker volume `carthing-yocto` on macOS or the same build directory on Linux (default `.build/superbird/build`, configurable via `YOCTO_BUILD_DIR`). Preparation preserves unchanged Dashie inputs. BitBake checks completed tasks and can skip work throughout the queue. The progress number includes skipped tasks. Look for `Tasks Summary` at the end or use `./dashie logs --latest` to count logged task starts and `do_compile` starts so far. A compile task can itself reuse earlier compiler output.

### Reclaim build space

Wait for the build to finish. If you plan to retry a failed build, keep its progress by running `./dashie build` again without cleaning first.

| Preview | Remove after confirmation | Scope |
| --- | --- | --- |
| `./dashie clean --dry-run` | `./dashie clean` | Remove development and local release `tmp` trees including logs, intermediate files, deployed images and Mac copies. Also remove the local build receipt. Keep downloads and reusable caches. |
| `./dashie clean --all --dry-run` | `./dashie clean --all` | Also remove the default build directory, downloaded layer checkouts, compiler and CI caches, cached releases and recovery tools. On macOS this deletes the entire `carthing-yocto` Docker volume. |

**On macOS**, cleanup offers to start Docker Desktop if Docker is unreachable. An offline dry run lists local files only and warns that the volume is unchecked. To clean just the checkout without contacting Docker, run `./dashie clean --all --local-only`. This leaves the potentially large `carthing-yocto` volume in place.

Check the Docker context shown before confirming. All checkouts using that volume share the same build data. Both modes leave Docker images and installed host utilities alone. On Linux, Dashie refuses cleanup when `YOCTO_BUILD_DIR` points outside the default build directory.

Both modes keep device backups, extracted firmware, private installers and the saved dashboard address in their standard locations. **Before deleting the checkout itself**, copy anything you need from `.build/` and any older `private/` directory to secure storage elsewhere.

### Build output

The build target is `dashie-image`. The expected full installer is `.build/superbird/build/tmp/deploy/images/superbird/dashie-image-superbird-flashthing.zip`. The Dashie layer selects BNEP, BlueZ networking, DHCP, time sync, Weston and Chromium Cast Shell. It omits the stock USB gadget, debug kiosk launcher, VNC, Weston demo clients, microphone setup, ALSA utilities and SWUpdate. The display uses Weston's DRM backend, desktop shell and on-screen keyboard. First-boot storage setup, boot slot checks and U-Boot environment tools remain enabled. The kiosk runs under a dedicated user.

### Recover the Car Thing Bluetooth firmware

Spotify Car Thing is the default and only supported board. Builds and downloads are generic. They contain an empty Bluetooth patch slot, regardless of what you have cached on your computer. The pinned board checkout includes a vendor copy, but Dashie excludes its package and never uses that copy as a fallback.

**From a backup** — Keep an independent backup of your device. Import a raw eMMC image, partition dump or extracted patch. A previously verified import under `.build/superbird/dashie-local/brcm/` still works.

```sh
./dashie firmware /path/to/your-backup.img
./dashie build
./dashie personalize
```

For a downloaded release, use `./dashie personalize /path/to/generic.zip` instead of rebuilding. Old images without the slot must be rebuilt. No device connection is needed for these commands.

**From a running device** — Use `./dashie firmware --ssh USER@HOST` on a computer that can already log in to the Car Thing. Verify the SSH host key first. This searches common firmware directories. It cannot enable SSH on stock firmware.

**From USB recovery** — Experimental and untested on hardware. Only use this on a Car Thing with the known 3,959,422,976-byte user area. Connect just that device while holding buttons 1 and 4. Run `./dashie firmware --usb`. The command checks for FlashThing CLI with `--bulkcmd`, libusb and a pinned PyUSB wheel. It asks before loading a temporary monitor into RAM, selects the eMMC user area and compares two reads of each block. Allow at least 4 GB of free space. Keep USB connected until the command finishes. Backups and checksums stay in `.build/backups/car-thing/`. Incomplete reads retain the `.partial` suffix. Disconnect and reconnect after recovery.

**This is not a complete restore backup.** The reader uses a fixed user-area size and does not read boot0, boot1 or boot configuration. A matching patch verifies the contents only. The raw scanner requires a contiguous, uncompressed copy. If recovery fails, keep the backup and use the extracted file or SSH path.

New imports go to `.build/firmware/car-thing/BCM20703A2.hcd`. Dashie checks the 44,163-byte patch against the pinned SHA-256. Personalization fills the reserved `dashie.hcd` file on the existing FAT environment partition in a separate ZIP under `.build/private/car-thing/`. The generic installer and release receipt stay unchanged. On every boot, the Bluetooth service validates the file before placing it in RAM for the kernel. Replacing the environment partition can erase the patch.

The guarded flash path prepares this private copy before asking for erase consent. Flashing remains disabled. Never share the private ZIP, patch or device backups.

Early boot stays blank. Weston displays the [Dashie logo](artwork/dashie.svg) while the touchscreen app starts.

## License and distribution

Dashie’s original source code, build scripts and documentation are licensed under the [Apache License 2.0](LICENSE). The [U-Boot patch](image/meta-dashie/recipes-bsp/superbird-uboot/files/0001-disable-boot-artwork.patch) follows upstream GPL-2.0-or-later. Dependencies and image components keep their own licenses. Dashie is an independent project unaffiliated with Spotify or Home Assistant.

The board layer labels the [Bluetooth firmware non-redistributable](https://github.com/JoeyEamigh/yocto-superbird/blob/6c72b0afe0c461f5e14b6256d949737f32d74055/meta-superbird/recipes-bsp/superbird-firmware/superbird-firmware.bb). Only the **generic** ZIP with an empty firmware slot is eligible for release verification. Private copies fail that check. Uploads remain on hold pending inspection of a completed generic image and third-party notices.

Before enabling distribution, inspect the actual filesystem and package manifest for restricted assets, review the bootloader, kernel, browser and included packages, and prepare the required notices, licenses and corresponding source for the exact build using the [Yocto license guidance](https://docs.yoctoproject.org/dev-manual/licenses.html). Review the release guard in `image/releases.py` separately from hardware validation.

## Creating releases after clearance

The following steps describe the planned release process. Once enabled, both paths produce a GitHub draft with `dashie-image-superbird-flashthing.zip` and its `.sha256` file. Review the draft and the hardware checklist below before publishing. Use a new tag such as `v0.1.0-rc.1` for testing. Tags with a hyphen are marked as prereleases. The guided installer only selects stable releases automatically.

### GitHub Actions on a public repository

Open **Actions → Build Dashie release → Run workflow**, select the default branch and enter a version tag. The [workflow](.github/workflows/release.yml) only runs on manual dispatch from the default branch when the repository is public. Pushes, tags and pull requests do not start the compiler. The build job has read access. A separate job receives the two verified files and creates the draft.

The workflow uses a standard Linux runner, selects only the Yocto shared-state mirror and restores caches from the release workflow’s own namespace. [Standard public runners are free](https://docs.github.com/en/billing/concepts/product-billing/github-actions), subject to [runner limits](https://docs.github.com/en/actions/reference/limits). A cold Yocto build with Chromium may exceed available disk or time. Use the local path below if needed.

[The hosted configuration](image/kas/hosted.yml) puts source downloads, Yocto shared state and compiler results under `ci-cache` inside the board checkout. Actions restores the closest matching build-input hash, then falls back to the same OS and architecture. BitBake and ccache decide which entries are reusable. [Snapshot selection](image/cache_snapshot.py) prioritizes compiler and Chromium work, with 2.5 GiB for shared state and 768 MiB each for source and compiler caches. Completed entries can survive a failed compile if the runner still has time and space to save them. Eviction and cache misses are expected. No installer ZIP, browser data or dashboard URL goes in this cache.

### Build locally and upload from the maintainer's machine

Use a clean, committed checkout pushed to the intended GitHub origin. Authenticate GitHub CLI with write access. No Actions job runs for this path.

```sh
./dashie build --release
./dashie release v0.1.0-rc.1
```

Local release builds always use the official Yocto mirror, regardless of `DASHIE_SSTATE`. They use a separate `build/release/` tree for BitBake outputs, downloads, compiler caches, shared state and hash data. On macOS this tree lives in the existing Docker volume. The first release build may need substantial extra space and time. Leave `YOCTO_BUILD_DIR` unset. Use `./dashie logs --release --latest` and `./dashie verify --release` to inspect it.

The build records the release profile, source commit and verified ZIP digest in `.build/local-build.json`. The release command checks all three, rejects existing tags and asks before uploading. Use `--prerelease` for a test release with a plain version tag. Use `--publish` only when ready to skip draft review. Each asset must be [under 2 GiB](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases).

## Before releasing an installer

For an interrupted first flash on test hardware, `./dashie user-area` is an experimental **offline** preparation step. Use it only after independently reading back both 2 MiB boot payloads and confirming identical SHA-256 digests. Supply that digest with `--boot-sha256` and the original local build ZIP digest with `--generic-sha256`. Keep the original generic ZIP, `dashie-local.zip` and cached Bluetooth patch in place. The command checks the supplied digests and compares the entire personalized WIC with the original plus the verified patch. It cannot check the connected device.

The private output `.build/private/car-thing/dashie-user-area.zip` contains a single non-sparse write starting at LBA 0. Applying it overwrites user storage including the partition table. It leaves the hardware boot partitions alone. Preparation does not flash anything. If preparation fails, any earlier ZIP may still exist. Do not use it.

**Do not flash the experimental ZIP on a device you rely on.** The [full installer](https://github.com/JoeyEamigh/yocto-superbird/blob/6c72b0afe0c461f5e14b6256d949737f32d74055/meta-superbird/classes/mainline-flashthing.bbclass) replaces the eMMC user layout and both hardware boot partitions. A backup of the eMMC user area alone cannot restore both boot partitions.

- Complete a clean build, check image fit and inspect the package manifest, enabled services, login policy and browser sandbox. Verify the final artifact and publish its checksum.
- Validate backup, readback and recovery of the user area, boot0, boot1 and boot configuration on test hardware. Verify a cold boot with USB power alone.
- Exercise first pairing with a real NAP, DHCP, local DNS, time sync, valid and rejected certificates, keyboard input on the HA login page and live dashboard controls. Test a power cycle and loss and restoration of the PAN link. Check session retention and provide a verified reset path.
- Document a tested NAP setup for Home Assistant users and a tested USB flash procedure before calling this a user release.

Run the host workflow tests with `python3 -m unittest discover -s image/tests -p 'test_*r*.py' -v`. These simulate installations and USB writes. For local setup tests use Python 3 with PyGObject, GTK 3 introspection and dbus-python. Run `python3 -m unittest discover -s image/tests -v` with a display for the touchscreen layout test. Tests use simulated Bluetooth calls.

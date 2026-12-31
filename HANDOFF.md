# Hardware validation checklist

Dashie is an experimental Yocto image for Spotify Car Thing. The goal is a standalone Home Assistant dashboard over Bluetooth Classic PAN. The installer currently stops at image verification. Keep that safeguard in place until recovery and cold boot have been tested on hardware.

## Home Assistant companion app

The personalized image reached the URL and keyboard screen on one Car Thing after a verified full user-area write. The earlier sparse erase timed out. Keep the installer hold in place. Start the next PAN test with this image unchanged.

Dashie PAN 0.1.2 reached **Ready** on Home Assistant OS in a Proxmox VM. An Intel AX201 disconnected during firmware loading and the host reclaimed it. After physical USB port passthrough, a host kernel block on `btusb` and a cold power cycle, the guest loaded the firmware and initialized BNEP. The Bluetooth integration loaded and ingress reported a ready adapter with zero paired devices. See the [Proxmox guide](dashie-pan/DOCS.md#proxmox-bluetooth-troubleshooting).

The [experimental app](dashie-pan/DOCS.md) has a private D-Bus simulation for numeric comparison and a separate isolated Linux guest test using virtual Ethernet in place of a radio. The guest obtained a DHCP lease and received DNS, mDNS and time replies. An unenrolled interface could not reach the test listener. After admission, the configured TCP port worked and another listening port remained blocked. This leaves the actual BNEP session mapping and Home Assistant listener unverified.

Run the app checks on Linux with system Python, PyYAML, python3-dbus, PyGObject and dbus-run-session.

```sh
/usr/bin/python3 -B -m unittest discover -s tests/pan -v
dbus-run-session -- /usr/bin/python3 -B tests/pan/bus_smoke.py
```

Before recommending the app for daily use, verify the following on Home Assistant OS.

- Install from the repository and check ingress, permissions, host D-Bus, NetworkServer1, adapter availability and coexistence with existing BLE devices. Check that stopping the app restores the adapter and removes its network resources.
- Test rejection, expiry, numeric comparison, reconnection and forgetting a peer. Confirm the kernel peer and interface match the enrolled device. Check DHCP stays off the LAN, forwarding stays blocked and unrelated paired devices cannot access the dashboard.
- Verify hostname resolution from Dashie, time sync, HTTP and HTTPS, Home Assistant login, the Chromium keyboard and live WebSocket updates. Repeat on USB power alone after restarting each end.

Verify the centered Dashie logo appears on the black Weston background before setup on the next image build. Early U-Boot artwork remains disabled.

## What has been tested

- A browser on an earlier firmware installation displayed a live Home Assistant dashboard. Touch input, an experimental keyboard and sign-in worked over a temporary USB network. This established that the device can run the UI. It did not exercise the Dashie image, Chromium keyboard or Bluetooth network.
- A separate PAN test reached the BlueZ network connection request but failed before a network interface appeared. The cause remains unresolved.
- A Car Thing user-area backup yielded the expected 44,163-byte Bluetooth patch. A synthetic GPT/FAT image verified private insertion and file readback. The automatic recovery reader and Bluetooth startup still need hardware validation.
- The Dashie test suite covers address entry, simulated pairing and network state, USB serial handoff through a virtual port, installer prompts, release selection and cache handling. The image dependency graph has been checked. An incremental macOS build succeeded. A clean build and a power-only boot after setup still need verification.

The slimmed image graph has 387 recipes and 5,370 task nodes on the Linux validation host, down from 405 and 5,662. This metadata check used local shared state with the BitBake host sanity check excluded because the validation environment blocks user namespaces. The normal build retains its checks. Measure build duration and image size on the target build host before drawing performance conclusions.

## macOS build result

On 2026-12-30, the incremental Apple Silicon build completed all 5,334 tasks. BitBake skipped 5,191 and ran 143. Of 247 requested shared-state outputs, 141 matched locally, 41 matched mirrors and 65 missed. Another 1,917 were already current.

All four warnings came from upstream metadata outside the Dashie dependency graph. Two flagged assignment spacing in the Meson 6.5 kernel recipes. The board selects `linux-superbird` 7.0.2. Two flagged conflicting `FILES` and `RRECOMMENDS` keys for `alsa-utils-alsactl` in the Meson layer and OpenEmbedded Core. Dashie omits `alsa-utils` and `superbird-audio`. Recheck the audio packaging if either returns.

The generic `dashie-image-superbird-flashthing.zip` passed the installer checks for archive contents, CRCs, flash instructions and the firmware placeholder. Its SHA-256 was `4823b0fdb99844e278be582cff1116f3bc33d5b8e5ad0f303e6c7e0d26fda919`. The build log did not include the Git revision. The operator subsequently reported that `./dashie personalize` succeeded on the Mac. The command verified the Bluetooth patch, read it back at the expected offset in the private ZIP, checked archive CRCs and confirmed the generic ZIP digest stayed unchanged. Full restoration remains unverified.

The Mac USB recovery test used FlashThing CLI 0.6.0 to load the RAM monitor. The vendor monitor returned only a success status for `mmc info` and rejected `help mmc`. The operator selected hardware partitions 0, 1 and 2 in turn and read the first 4 KiB twice through PyUSB. Each pair matched, the three samples differed, and the user-area sample matched the prior backup. Reselecting the user area succeeded. The monitor rejected the tested EXT_CSD reads and `mmc partconf 1`.

The private installer contained a 2,097,152-byte boot payload and a sector-aligned 1,430,275,072-byte WIC image with env, both boot/root pairs and bandaid. The WIC fits the 3,959,422,976-byte user area. The last 4 KiB of the intended 2 MiB boot range was readable on both boot0 and boot1. The monitor then confirmed user-area selection. These checks establish sample reads only. Boot settings and restoration remain unverified.

### Interrupted first flash

FlashThing 0.6.0 reported both 2 MiB boot writes and reached the sparse user-area erase at LBA 0 (2,793,472 sectors). About 10.1 seconds later it returned a USB timeout. This is consistent with the 10-second command timeout in `src/usb.rs`. The erase result is unknown. The sparse path in `src/aml.rs` waits for erase success before streaming any WIC data. Treat the device as partially flashed.

A delayed USB reply contained `success`. After re-entering mask ROM and loading the monitor again, both 2 MiB boot payloads matched the private installer byte for byte. Four 4 KiB user-area reads at 0, 4, 128 and 1,024 MiB returned zeros. The primary GPT signature was absent. These samples cannot establish the state of the entire erased range.

The operator prepared a non-sparse WIC-only ZIP with `./dashie user-area`. FlashThing reported all 1,430,275,072 bytes written in 204.2 seconds and returned `done!`. This retry omitted the boot partitions and bulk erase. The operator read back the full 1,430,275,072-byte WIC range in 104.2 seconds. Its SHA-256 matched the personalized WIC. This verifies the written range and the earlier checks covered both boot payloads. Keep public flashing disabled pending recovery and hardware validation.

### First boot

After a power cycle with USB data connected, the device displayed the Home Assistant address field and on-screen setup keyboard. macOS enumerated Dashie Setup and a USB modem serial port. The next checks are the URL handoff, touch input, Bluetooth PAN pairing and dashboard access. A power-only boot after setup and full restoration remain unverified.

## Shared-state audit

On 2026-12-30, a cold ARM64 low-memory model of the pinned board build contained 384 recipes and 2,164 cacheable task outputs. We generated dependency graphs without compiling, compared task signatures with the upstream board profile and checked the exact archive paths on both mirrors. We modeled the ARM64 container on a Linux host with a fresh hash database. These are availability checks. Local hash history, host configuration and mirror contents can change the outcome.

| Configuration | Available outputs | Sysroots | Package tasks |
| --- | ---: | ---: | ---: |
| Yocto hash service, both mirrors | 568 | 9 | 0 |
| BridgeThing hash service, both mirrors | 1,895 | 358 | 135 |
| BridgeThing plus pinned BlueZ and systemd defaults | 1,936 | 367 | 145 |

The final model matched every native and cross sysroot. Chromium and GTK matched the upstream package tasks. Dashie still writes its own IPKs with its own maintainer metadata. The 12 missing package tasks were `base-files`, `cursor-suppress`, `dashie-kiosk`, `grub-efi`, `linux-superbird`, `os-release`, `packagegroup-superbird-runtime`, `superbird-bluetooth`, `superbird-init`, `superbird-uboot`, `superbird-weston-init` and `weston`. Some are configuration-only recipes. Keep the kernel fragment and configuration checks for BNEP, USB serial and Chromium sandbox support.

On the Mac, compare `./dashie logs --latest` with `./dashie stats --cache` to check actual restores and compile attempts. When updating the board pin, verify that BlueZ still enables network-profiles and systemd enables networkd, resolved and timesyncd. Check those services and PAN operation on hardware.

## Validation sequence

1. Build from a clean checkout. Check the image size against the target eMMC, inspect the package manifest and verify the archive instructions. Check that remote administration, debug ports, default credentials and browser sandbox exceptions are absent. Confirm the Weston desktop shell, keyboard, DRM backend and slot health tools are present. Check that the VNC backend, its remote-access PAM rule, SWUpdate and audio utilities are absent.
2. Verify that the generic environment partition contains only the placeholder and the root filesystem has only the runtime symlink for BCM20703A2. Check that the private copy carries the expected SHA-256 in the FAT file. On dedicated test hardware, establish a recovery procedure. Preserve the eMMC user area, boot0, boot1 and boot configuration. Verify the backups independently and test restoration before relying on them.
3. Verify the Bluetooth patch is present under /run/dashie-bt before btattach and is rejected if damaged. Test first boot and the temporary USB serial setup. Confirm that the computer sends only the dashboard URL, the touchscreen displays it for review and the serial service closes after successful setup.
4. Verify pairing with a real Bluetooth network access point, DHCP, local name resolution, time sync and dashboard reachability. Test valid and invalid TLS certificates. Check that removing USB data leaves the dashboard online.
5. Confirm touchscreen login, keyboard layout changes, live controls, session persistence and reconnection after losing the PAN link. Repeat from a cold boot with power alone.
6. Verify a factory reset clears browser data, Bluetooth bonds and dashboard settings. Publish reproducible setup, recovery and reset instructions before enabling installation.

## Reporting results

Include the source revision, image digest, hardware revision, test steps and observed result. Keep full device backups and raw logs outside Git. Redact serial numbers, network addresses, private URLs, pairing codes, credentials and browser session data before posting reports.

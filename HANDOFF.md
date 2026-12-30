# Hardware validation checklist

Dashie is an experimental Yocto image for Spotify Car Thing. The goal is a standalone Home Assistant dashboard over Bluetooth Classic PAN. The installer currently stops at image verification. Keep that safeguard in place until recovery and cold boot have been tested on hardware.

## What has been tested

- A browser on an earlier firmware installation displayed a live Home Assistant dashboard. Touch input, an experimental keyboard and sign-in worked over a temporary USB network. This established that the device can run the UI. It did not exercise the Dashie image, Chromium keyboard or Bluetooth network.
- A separate PAN test reached the BlueZ network connection request but failed before a network interface appeared. The cause remains unresolved.
- A Car Thing user-area backup yielded the expected 44,163-byte Bluetooth patch. A synthetic GPT/FAT image verified private insertion and file readback. The automatic recovery reader and Bluetooth startup still need hardware validation.
- The Dashie test suite covers address entry, simulated pairing and network state, USB serial handoff through a virtual port, installer prompts, release selection and cache handling. The image dependency graph has been checked. The full build and a cold boot still need verification.

The slimmed image graph has 387 recipes and 5,370 task nodes on the Linux validation host, down from 405 and 5,662. This metadata check used local shared state with the BitBake host sanity check excluded because the validation environment blocks user namespaces. The normal build retains its checks. Measure build duration and image size on the target build host before drawing performance conclusions.

## Validation sequence

1. Build from a clean checkout. Check the image size against the target eMMC, inspect the package manifest and verify the archive instructions. Check that remote administration, debug ports, default credentials and browser sandbox exceptions are absent. Confirm the Weston desktop shell, keyboard, DRM backend and slot health tools are present. Check that the VNC backend, its remote-access PAM rule, SWUpdate and audio utilities are absent.
2. Verify that the generic environment partition contains only the placeholder and the root filesystem has only the runtime symlink for BCM20703A2. Check that the private copy carries the expected SHA-256 in the FAT file. On dedicated test hardware, establish a recovery procedure. Preserve the eMMC user area, boot0, boot1 and boot configuration. Verify the backups independently and test restoration before relying on them.
3. Verify the Bluetooth patch is present under /run/dashie-bt before btattach and is rejected if damaged. Test first boot and the temporary USB serial setup. Confirm that the computer sends only the dashboard URL, the touchscreen displays it for review and the serial service closes after successful setup.
4. Verify pairing with a real Bluetooth network access point, DHCP, local name resolution, time sync and dashboard reachability. Test valid and invalid TLS certificates. Check that removing USB data leaves the dashboard online.
5. Confirm touchscreen login, keyboard layout changes, live controls, session persistence and reconnection after losing the PAN link. Repeat from a cold boot with power alone.
6. Verify a factory reset clears browser data, Bluetooth bonds and dashboard settings. Publish reproducible setup, recovery and reset instructions before enabling installation.

## Reporting results

Include the source revision, image digest, hardware revision, test steps and observed result. Keep full device backups and raw logs outside Git. Redact serial numbers, network addresses, private URLs, pairing codes, credentials and browser session data before posting reports.

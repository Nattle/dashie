# Hardware validation checklist

Dashie is an experimental Yocto image for Spotify Car Thing. The goal is a standalone Home Assistant dashboard over Bluetooth Classic PAN. The installer currently stops at image verification. Keep that safeguard in place until recovery and cold boot have been tested on hardware.

## What has been tested

- A browser on an earlier firmware installation displayed a live Home Assistant dashboard. Touch input, an experimental keyboard and sign-in worked over a temporary USB network. This established that the device can run the UI. It did not exercise the Dashie image, Chromium keyboard or Bluetooth network.
- A separate PAN test reached the BlueZ network connection request but failed before a network interface appeared. The cause remains unresolved.
- The Dashie test suite covers address entry, simulated pairing and network state, USB serial handoff through a virtual port, installer prompts, release selection and cache handling. The image dependency graph has been checked. The full build and a cold boot still need verification.

## Validation sequence

1. Build from a clean checkout. Check the image size against the target eMMC, inspect the package manifest and verify the archive instructions. Check that remote administration, debug ports, default credentials and browser sandbox exceptions are absent.
2. On dedicated test hardware, establish a recovery procedure. Preserve the eMMC user area, boot0, boot1 and boot configuration. Verify the backups independently and test restoration before relying on them.
3. Test first boot and the temporary USB serial setup. Confirm that the computer sends only the dashboard URL, the touchscreen displays it for review and the serial service closes after successful setup.
4. Verify pairing with a real Bluetooth network access point, DHCP, local name resolution, time sync and dashboard reachability. Test valid and invalid TLS certificates. Check that removing USB data leaves the dashboard online.
5. Confirm touchscreen login, keyboard layout changes, live controls, session persistence and reconnection after losing the PAN link. Repeat from a cold boot with power alone.
6. Verify a factory reset clears browser data, Bluetooth bonds and dashboard settings. Publish reproducible setup, recovery and reset instructions before enabling installation.

## Reporting results

Include the source revision, image digest, hardware revision, test steps and observed result. Keep full device backups and raw logs outside Git. Redact serial numbers, network addresses, private URLs, pairing codes, credentials and browser session data before posting reports.

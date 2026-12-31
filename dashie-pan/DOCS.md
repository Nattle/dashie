# Pair a Dashie

## Before installing

Use Home Assistant OS on amd64 or aarch64 with a **local Bluetooth Classic radio**. A BLE proxy alone cannot carry the dashboard. If Home Assistant OS runs in a VM, pass a compatible USB radio through to that VM. Start with a spare radio if other devices depend on Bluetooth.

The host needs Linux bridge, BNEP and nftables bridge filtering support, a powered BlueZ adapter exposing [NetworkServer1](https://bluez.readthedocs.io/en/latest/network-api/) and an available NAP registration. Check the permissions below. For an installation in a VM, see [Proxmox Bluetooth troubleshooting](#proxmox-bluetooth-troubleshooting).

1. In Home Assistant, open **Settings → Apps → Install app**. In the store menu, choose **Repositories** and add `https://github.com/Nattle/dashie`. Older versions call apps add-ons.
2. Install **Dashie PAN**. Home Assistant builds the app locally. Internet access is required for installation.
3. For a standard Home Assistant installation, leave the defaults. Otherwise review **Configuration** and save any changes. Start the app and open its web UI as an administrator.
4. Check the adapter name and address. Choose **Pair a Dashie**. Pairing stays open for up to 90 seconds.
5. On Dashie, accept the same dashboard address, tap **Find PAN** and choose the matching adapter. Compare the six digits on both screens. Confirm both prompts only if they match.
6. Wait for **Connected to PAN**. Sign into Home Assistant on the Car Thing. Keep the app running and enable start on boot. After testing a restart, the flashing computer can be disconnected.

**Forget** removes the selected Bluetooth bond on this host. It does not sign the browser out of Home Assistant. Sign out on Dashie or revoke its Home Assistant session separately before giving the device away. Remove pairings before uninstalling if you want to clear BlueZ trust.

## Configuration

| Option | Default | When to change it |
| --- | --- | --- |
| `adapter` | `auto` | With multiple radios, select the local Linux adapter, for example `hci1`. Enrollment is scoped to the adapter's Bluetooth address. |
| `dashboard_url` | `http://homeassistant.local:8123` | Enter the same full URL on Dashie. Port 80 requires `http://homeassistant.local` and a server on port 80. A custom HTTPS name needs a matching trusted certificate. |
| `subnet` | `10.77.0.0/29` | Pick an unused private IPv4 /29 that does not overlap any LAN, VPN or container route. The first usable address belongs to the host. |

The dashboard must accept connections on the PAN gateway address and configured TCP port. The path is for the browser. The firewall permits the **entire port**, including WebSockets and other services sharing that listener. Choose a dedicated Home Assistant listener. Use the normal Home Assistant authentication flow. Keep credentials, access tokens and query strings out of the URL. For HTTP, the connection relies on Bluetooth link security. Use HTTPS for end-to-end transport security.

The app answers DNS for the configured hostname with the PAN gateway and provides a small IPv4 mDNS responder for a `.local` name. It serves DHCP and time from the host clock, with no upstream DNS or default route. External identity providers, off-host assets and redirects to other names may fail. For a separate LAN server, use an existing routed NAP instead.

## Permissions and isolation

- The pairing UI accepts requests from Supervisor ingress on its internal network. The app requests host D-Bus to register the Bluetooth service. During pairing it temporarily requests the default [BlueZ agent](https://bluez.readthedocs.io/en/latest/agent-api/), so avoid pairing other Bluetooth devices at the same time. It restores the flags it changed when the window closes. Successful confirmation sets BlueZ's device-wide Trusted flag for reconnects. Other host Bluetooth services can honor that flag.
- Host networking, NET_ADMIN and NET_RAW allow the app to manage a dedicated bridge, read kernel BNEP sessions and install nftables rules. These are powerful permissions. The app does not request Docker access, full host access, Home Assistant API credentials or permission to set the system clock.
- Only enrolled peers on the `dashie-pan` bridge receive temporary packet admission. The app refreshes this while the Bluetooth session exists. The `dashie_pan` tables restrict inbound access and drop forwarding and peer-to-peer bridging. The app never adds a LAN port or changes global forwarding. Existing host firewalls can still deny dashboard access.
- BlueZ stores link keys. The app stores enrolled Bluetooth addresses in its data directory. Dashboard traffic goes straight to the host's listener. Passwords and browser sessions stay outside the app.

## Proxmox Bluetooth troubleshooting

If Dashie says **No local Bluetooth adapter** or Home Assistant shows both **Online** and **Failed setup**, start with the VM’s USB assignment. The radio must finish starting inside Home Assistant OS before Dashie can use it. No Car Thing reflash is needed for these checks.

Run the shell commands below as root on the **Proxmox node hosting the VM**. Leave Dashie PAN open while checking the adapter. It retries every 15 seconds. Stop once the page says **Ready**.

### 1. Assign the Bluetooth radio to the VM

1. Run `lsusb` on the node. Find the radio’s vendor and product ID. For example, an Intel AX201 can appear as `8087:0026`. Use your own ID.
2. In Proxmox, select the Home Assistant VM → **Hardware**. If the radio is missing, choose **Add → USB Device**. Pick the radio by vendor and product ID or by physical USB port. This gives the VM exclusive access.
3. If the device keeps disconnecting or you have identical radios, edit the existing assignment to use **USB Port**. Match the bus and device number from `lsusb` to `lsusb -t`. For example, bus 001, port 010 directly on the root hub maps to `1-10`. A device number can change on reconnect. Keep only one assignment for this radio.
4. If adding it live did not work, gracefully shut down and start the Home Assistant VM. Automations will pause. In Home Assistant check **Settings → Devices & services → Bluetooth**. Set Dashie PAN’s adapter to `auto` for a single radio, or select the correct `hci` name for multiple radios.

### 2. Compare host and guest logs

On Proxmox, inspect the radio’s interfaces and recent kernel messages.

```sh
lsusb
lsusb -t
journalctl -k -b | grep -Ei 'btusb|hci[0-9]|usb disconnect|error -71' | tail -40
```

In Home Assistant, open **Settings → System → Logs** and select **Host**. Compare events at the same time on both systems.

| Observation | Next step |
| --- | --- |
| Proxmox shows `Driver=usbfs` for the radio | Consistent with USB passthrough. Confirm that Home Assistant logs show firmware loading and the controller booting. |
| Proxmox shows `Driver=btusb` on the radio after the VM starts | The host owns the interface. Recheck the assignment. If the host reloads firmware right after the guest logs a USB disconnect, consider step 3. |
| The radio disappears from `lsusb` and Proxmox reports descriptor error `-71` | USB enumeration failed. For a removable radio, try reconnecting it. For a stuck internal radio, see the cold start in step 4. This error alone does not establish a driver conflict. |
| Bluetooth loads but Dashie reports `NetworkServer1` unavailable | Check BlueZ network support and kernel BNEP support. Skip the host driver change. |

On one Intel AX201, Proxmox reclaimed the controller during a firmware reset. Home Assistant OS logged `FW download error recovery failed (-19)`. Assigning the physical port, blocking the Proxmox driver at boot and cold-starting the host together restored the radio. A temporary modprobe blacklist alone did not keep the driver unloaded in this case.

### 3. Only for a confirmed driver conflict on a GRUB host

**This disables all USB Bluetooth handled by `btusb` on the Proxmox node.** If other host services rely on it, try passing through a dedicated radio without the global block. Avoid changing boot settings on a shared node without a maintenance window and console access. Save this guide on another device first.

Confirm the bootloader using the [Proxmox administration guide](https://pve.proxmox.com/pve-docs/pve-admin-guide.pdf). These instructions apply to GRUB. Skip them on systemd-boot or if unsure.

**One-boot test.** At the next boot, highlight the normal GRUB entry and press **e**. Append a space and `module_blacklist=btusb` to the line starting with `linux`. Press **Ctrl+X** to boot. This edit expires on the next restart.

**Persistent setting.** To keep the block across boots, run the following on Proxmox. The command refuses to overwrite an existing file. Stop on any error.

```sh
mkdir -p /etc/default/grub.d
( set -C
  echo 'GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX module_blacklist=btusb"' > /etc/default/grub.d/dashie-bluetooth.cfg
) && update-grub
grep 'module_blacklist=btusb' /boot/grub/grub.cfg | head -3
```

Verify that the normal kernel entry includes `module_blacklist=btusb` before restarting. Do not edit the generated `grub.cfg` directly. The [kernel parameter](https://docs.kernel.org/admin-guide/kernel-parameters.html) applies to the Proxmox kernel. Home Assistant OS still needs its own Bluetooth driver.

### 4. Restart and verify

Schedule downtime for **all guests**. For a radio stuck after a firmware reset, gracefully shut down the guests and power off the physical node. Once it is fully off, disconnect power for 60 seconds, reconnect and start it. A VM reboot alone may leave the internal controller powered.

After the VM starts, run these checks on Proxmox.

```sh
cat /proc/cmdline
lsmod | grep '^btusb '
lsusb
lsusb -t
```

If you applied the block, the command line should contain `module_blacklist=btusb` and the module check should return no output. Confirm the radio is visible again. In Home Assistant, wait for Bluetooth and Dashie PAN to finish starting. **Ready** confirms the app sees the radio. Choose **Pair a Dashie**, tap **Find PAN** on the Car Thing and confirm matching codes. Check dashboard access separately.

### Undo the host change

A one-boot edit expires automatically. If you created the dedicated GRUB file above, remove that file only and regenerate the boot menu.

```sh
rm /etc/default/grub.d/dashie-bluetooth.cfg && update-grub
```

Check that the update succeeded and reboot the node during a maintenance window. To return the adapter to Proxmox, also remove its USB assignment from the VM’s **Hardware** tab.

## Troubleshooting

- The page retries startup checks every 15 seconds. For missing adapters or NetworkServer1, check radio ownership, power, Classic support and the host BlueZ network plugin. A separate Bluetooth proxy cannot add these capabilities.
- Check app logs for network conflicts or denied permissions. Avoid running two NAPs on the same adapter. After an abrupt container kill, a leftover bridge or firewall table may prevent startup. A host reboot clears these volatile resources. The app refuses to take over existing names.
- **Connected to PAN** confirms a kernel link. Check DHCP, hostname and the dashboard listener separately. With the defaults and plain HTTP, try `http://10.77.0.1:8123` on Dashie to isolate mDNS. Check host time and certificates for HTTPS. Keep certificate checks enabled.
- If pairing was interrupted after one side saved a bond, clear the stale pairing on both ends and repeat. Keep a separate way to administer Home Assistant during experimental testing.

# Pair a Dashie

## Before installing

Use Home Assistant OS on amd64 or aarch64 with a **local Bluetooth Classic radio**. A BLE proxy alone cannot carry the dashboard. If Home Assistant OS runs in a VM, pass a compatible USB radio through to that VM. Start with a spare radio if other devices depend on Bluetooth.

The host needs Linux bridge, BNEP and nftables bridge filtering support, a powered BlueZ adapter exposing [NetworkServer1](https://bluez.readthedocs.io/en/latest/network-api/) and an available NAP registration. Check the permissions below. This first version still needs a real Home Assistant OS test.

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

## Troubleshooting

- The page retries startup checks every 15 seconds. For missing adapters or NetworkServer1, check radio ownership, power, Classic support and the host BlueZ network plugin. A separate Bluetooth proxy cannot add these capabilities.
- Check app logs for network conflicts or denied permissions. Avoid running two NAPs on the same adapter. After an abrupt container kill, a leftover bridge or firewall table may prevent startup. A host reboot clears these volatile resources. The app refuses to take over existing names.
- **Connected to PAN** confirms a kernel link. Check DHCP, hostname and the dashboard listener separately. With the defaults and plain HTTP, try `http://10.77.0.1:8123` on Dashie to isolate mDNS. Check host time and certificates for HTTPS. Keep certificate checks enabled.
- If pairing was interrupted after one side saved a bond, clear the stale pairing on both ends and repeat. Keep a separate way to administer Home Assistant during experimental testing.

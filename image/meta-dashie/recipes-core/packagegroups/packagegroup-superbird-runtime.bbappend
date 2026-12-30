# The BSP clock package masks timesyncd. The USB gadget pulls in adbd.
RDEPENDS:${PN}:remove = "superbird-firmware superbird-usb-gadget superbird-usb-role superbird-clock superbird-mdns"

# The kiosk disables audio output and has no microphone or SWUpdate frontend.
# Keep storage provisioning, slot health checks and the U-Boot environment tools.
RDEPENDS:${PN}:remove = "alsa-utils superbird-audio swupdate swupdate-config"

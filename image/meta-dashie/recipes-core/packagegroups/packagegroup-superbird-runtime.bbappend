# The BSP clock package masks timesyncd. The USB gadget pulls in adbd.
RDEPENDS:${PN}:remove = "superbird-firmware superbird-usb-gadget superbird-usb-role superbird-clock superbird-mdns"

FILESEXTRAPATHS:prepend := "${THISDIR}/files:"
SRC_URI += "file://dashie.cfg"
do_configure:append() {
    grep -qx CONFIG_BT_BNEP=y ${B}/.config || bbfatal "Missing Bluetooth PAN support"
    grep -qx CONFIG_USB_CONFIGFS_ACM=y ${B}/.config || bbfatal "Missing USB setup serial function"
}

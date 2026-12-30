FILESEXTRAPATHS:prepend := "${THISDIR}/files:"
SRC_URI += "file://dashie.cfg"
do_configure:append() {
    for feature in USER_NS SECCOMP SECCOMP_FILTER; do
        grep -qx "CONFIG_$feature=y" ${B}/.config || bbfatal "Missing Chromium sandbox support: $feature"
    done
    grep -qx CONFIG_BT_BNEP=y ${B}/.config || bbfatal "Missing Bluetooth PAN support"
    grep -qx CONFIG_USB_CONFIGFS_ACM=y ${B}/.config || bbfatal "Missing USB setup serial function"
}

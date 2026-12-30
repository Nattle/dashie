# Prefer the owner's verified copy when present. Never include it in Git.
FILESEXTRAPATHS:prepend := "${THISDIR}/../../../dashie-local:"
do_install:prepend() {
    echo "7867d65f61d212be52d2dd0ccd5e152c48417d3bb2f0f11a93fbcf423b7fa206  ${S}/brcm/BCM20703A2.hcd" | sha256sum -c - || bbfatal "Unexpected Bluetooth firmware"
}

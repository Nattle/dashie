require recipes-core/images/superbird-bsp-image.bb
SUMMARY = "Dashie Home Assistant PAN kiosk"
DESCRIPTION = "Standalone Bluetooth PAN client with local touchscreen setup"
IMAGE_FEATURES = ""
EXTRA_IMAGE_FEATURES = ""
IMAGE_INSTALL:append = " mesa weston blank-cursor cursor-suppress superbird-fbpaint superbird-weston-init-kiosk dashie-kiosk"
PACKAGE_EXCLUDE += "superbird-firmware android-tools-adbd chromium-kiosk openssh-sshd dropbear"

# Omit the board layer's boot bitmap from both WIC slots and the build graph.
IMAGE_BOOT_FILES:remove = "logo.bmp;logo.bmp"
python () {
    deps = (d.getVarFlag("do_image_wic", "depends", False) or "").split()
    d.setVarFlag("do_image_wic", "depends", " ".join(x for x in deps if x != "superbird-logo:do_deploy"))
}

# Catch accidental reintroduction via an alternative firmware package.
ROOTFS_POSTPROCESS_COMMAND += "dashie_check_radio;"
dashie_check_radio() {
    [ -x "${IMAGE_ROOTFS}${libexecdir}/dashie-load-bt" ] || bbfatal "Missing executable Bluetooth patch loader"
    [ -f "${IMAGE_ROOTFS}${systemd_system_unitdir}/superbird-bluetooth.service.d/firmware.conf" ] || bbfatal "Missing Bluetooth firmware service override"
    fw="${IMAGE_ROOTFS}${nonarch_base_libdir}/firmware/brcm/BCM20703A2.hcd"
    [ "$(readlink "$fw")" = /run/dashie-bt/patch.hcd ] || bbfatal "Expected external Car Thing firmware"
}

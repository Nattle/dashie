# The board's weston-kiosk.ini uses DRM, desktop-shell and weston-keyboard.
# The nested Wayland backend is only needed to run Weston inside another compositor.
PACKAGECONFIG:remove = "vnc headless wayland clients screenshare shell-fullscreen shell-ivi shell-kiosk"

# The board layer also enables VNC dependencies outside PACKAGECONFIG.
DEPENDS:remove = "aml"
PACKAGES:remove = "${PN}-vnc-backend"
RDEPENDS:${PN}-vnc-backend = ""
# The BSP unconditionally installs a remote-access PAM rule. With VNC off
# Meson skips the directory, so provide it for that step and drop the rule.
do_install:prepend() {
    install -d ${D}${sysconfdir}/pam.d
}
do_install:append() {
    rm -f ${D}${sysconfdir}/pam.d/weston-remote-access
}

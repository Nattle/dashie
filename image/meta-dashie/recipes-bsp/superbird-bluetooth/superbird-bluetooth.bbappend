# Snapshot and check the owner-supplied file before btattach starts.
# Remain independent of the writable data partition and browser account.
FILESEXTRAPATHS:prepend := "${THISDIR}/files:"
SRC_URI += "file://load-bt-patch"
RDEPENDS:${PN} += "python3-core python3-crypt"
do_install:append() {
    install -Dm0755 ${UNPACKDIR}/load-bt-patch ${D}${libexecdir}/dashie-load-bt
    install -d ${D}${nonarch_base_libdir}/firmware/brcm
    ln -s /run/dashie-bt/patch.hcd ${D}${nonarch_base_libdir}/firmware/brcm/BCM20703A2.hcd
    install -d ${D}${systemd_system_unitdir}/superbird-bluetooth.service.d
    cat > ${D}${systemd_system_unitdir}/superbird-bluetooth.service.d/firmware.conf <<'CONF'
[Unit]
RequiresMountsFor=/mnt/uboot-env

[Service]
RuntimeDirectory=dashie-bt
RuntimeDirectoryMode=0700
ExecStartPre=/usr/libexec/dashie-load-bt
CONF
}
FILES:${PN} += " \
    ${libexecdir}/dashie-load-bt \
    ${nonarch_base_libdir}/firmware/brcm/BCM20703A2.hcd \
    ${systemd_system_unitdir}/superbird-bluetooth.service.d \
"

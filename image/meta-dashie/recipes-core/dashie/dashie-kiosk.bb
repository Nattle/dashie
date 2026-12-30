SUMMARY = "Dashie touchscreen setup and persistent PAN session"
LICENSE = "Apache-2.0"
LIC_FILES_CHKSUM = "file://${COMMON_LICENSE_DIR}/Apache-2.0;md5=89aea4e17d99a7cacdbeed46a0096b10"
inherit systemd useradd
USERADD_PACKAGES = "${PN}"
USERADD_PARAM:${PN} = "--system --user-group --home-dir /var/lib/dashie --no-create-home --shell /sbin/nologin dashie"
SRC_URI = "file://dashie.py file://dashboard.py file://setup-usb file://dashie-usb.service file://dashie.service file://10-dashie.network file://90-dashie-mdns.conf file://socket-access"
S = "${UNPACKDIR}"
SYSTEMD_SERVICE:${PN} = "dashie.service dashie-usb.service"
RDEPENDS:${PN} = "bluez5 systemd-networkd gtk+3 python3-core python3-dbus python3-pygobject python3-json python3-netclient python3-io python3-terminal python3-misc chromium-ozone-wayland ca-certificates liberation-fonts"
do_install() {
    install -Dm0755 ${S}/dashie.py ${D}${libexecdir}/dashie/kiosk.py
    install -Dm0644 ${S}/dashboard.py ${D}${libexecdir}/dashie/dashboard.py
    install -Dm0755 ${S}/setup-usb ${D}${libexecdir}/dashie/setup-usb
    install -Dm0644 ${S}/dashie-usb.service ${D}${systemd_system_unitdir}/dashie-usb.service
    install -Dm0755 ${S}/socket-access ${D}${libexecdir}/dashie-socket
    install -Dm0644 ${S}/dashie.service ${D}${systemd_system_unitdir}/dashie.service
    install -Dm0644 ${S}/10-dashie.network ${D}${sysconfdir}/systemd/network/10-dashie.network
    install -Dm0644 ${S}/90-dashie-mdns.conf ${D}${sysconfdir}/systemd/resolved.conf.d/90-dashie-mdns.conf
}

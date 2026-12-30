# The BSP installer expects a splash file. Supply an empty staging file
# instead of fetching the artwork and remove it before packaging.
SRC_URI:remove = "file://${SUPERBIRD_WESTON_SPLASH_IMAGE}"
do_install:prepend() {
    : > "${S}/${SUPERBIRD_WESTON_SPLASH_IMAGE}"
}
do_install:append() {
    rm -f ${D}${datadir}/superbird/splash.png
    sed -i '/^background-image=/d; /^background-type=/d' \
        ${D}${sysconfdir}/weston-kiosk.ini ${D}${sysconfdir}/weston-dev.ini
}

require recipes-core/images/superbird-bsp-image.bb
SUMMARY = "Dashie Home Assistant PAN kiosk"
DESCRIPTION = "Standalone Bluetooth PAN client with local touchscreen setup"
IMAGE_FEATURES = ""
EXTRA_IMAGE_FEATURES = ""
IMAGE_INSTALL:append = " mesa weston blank-cursor cursor-suppress superbird-fbpaint superbird-weston-init-kiosk dashie-kiosk"
PACKAGE_EXCLUDE += "android-tools-adbd chromium-kiosk openssh-sshd dropbear"

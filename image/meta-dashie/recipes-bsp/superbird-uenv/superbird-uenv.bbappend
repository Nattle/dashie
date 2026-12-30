# The host fills this fixed-size file in a private copy of the WIC. Keep
# the generic image independent of any locally recovered firmware.
do_compile:append() {
    printf 'DASHIE-CAR-THING-BCM20703A2-V1' > ${B}/dashie.hcd
    truncate -s 44163 ${B}/dashie.hcd
    mcopy -i ${B}/superbird-uenv.vfat ${B}/dashie.hcd ::dashie.hcd
}

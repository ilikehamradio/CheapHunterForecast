# Emulated Raspberry Pi for the install-guide shots

```sh
docker build -t chf-pi-emulator .
# card.raw: the card Raspberry Pi Imager wrote (16 GiB, a power of two); boot/: kernel8.img from its boot
# partition and pi3bp-dwc2.dtb (bcm2710-rpi-3-b-plus.dtb + overlays/dwc2.dtbo via fdtoverlay, dr_mode=host, the
# watchdog@7e100000 node disabled); cmdline.orig: its cmdline.txt; drive.img: an exFAT image labelled CHFPHOTOS
docker run -d --name pi --user 1000:1000 -p 127.0.0.1:2223:22 -p 127.0.0.1:18081:80 -v "$PWD":/w -w /w \
    chf-pi-emulator ./run-pi.sh
```

QEMU's user-mode network (its default `10.0.2.x` addresses) only; the Pi is reached through the forwarded ports
on `127.0.0.1`. No KVM, no root on the host. See [../../README.md](../../README.md#install-guide-shots-virtual-machines).

#!/bin/sh
# Runs inside the chf-installdocs-qemu container: an emulated Raspberry Pi 3 B+ (TCG, no KVM), booting the card
# Raspberry Pi Imager wrote. Emulator-only changes: the board's dwc2 USB overlay and no watchdog in the device
# tree, no initramfs (its first-boot resize is done on the image file instead), console on the first UART.
CMD=$(sed 's/console=serial0,115200/console=ttyAMA0,115200/; s/ resize / /' cmdline.orig)
exec qemu-system-aarch64 -M raspi3b -cpu cortex-a53 -smp 4 -m 1G \
  -kernel boot/kernel8.img -dtb boot/pi3bp-dwc2.dtb \
  -drive file=card.raw,format=raw,if=sd \
  -append "$CMD" \
  -device usb-net,netdev=n0 -netdev user,id=n0,ipv6=off,hostname=trailcam,hostfwd=tcp::22-:22,hostfwd=tcp::80-:80,hostfwd=tcp::2222-:2222 \
  -drive if=none,id=photos,file=drive.img,format=raw -device usb-storage,drive=photos,id=photosdev \
  -device usb-kbd -display none -serial file:serial.log -monitor unix:monitor.sock,server,nowait

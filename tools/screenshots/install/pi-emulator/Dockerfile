FROM debian:trixie
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends qemu-system-arm qemu-utils mtools fdisk xz-utils openssh-client e2fsprogs device-tree-compiler exfatprogs dosfstools ca-certificates && rm -rf /var/lib/apt/lists/*

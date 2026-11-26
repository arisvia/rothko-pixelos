#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Provision Ubuntu 24.04 (WSL2 or native Linux) for building PixelOS seventeen
# for Redmi K70 Ultra (rothko, MT6989) and unpacking HyperOS fastboot packages.

set -euo pipefail

if [[ "${EUID}" -eq 0 ]]; then
  SUDO=""
else
  SUDO="sudo"
fi

echo "==> Checking host environment..."
uname -a
if grep -qi microsoft /proc/version 2>/dev/null; then
  echo "Detected WSL2 environment."
fi

MEM_GB=$(awk '/MemTotal/ {printf "%.1f", $2/1024/1024}' /proc/meminfo)
SWAP_GB=$(awk '/SwapTotal/ {printf "%.1f", $2/1024/1024}' /proc/meminfo)
echo "Memory: ${MEM_GB} GiB | Swap: ${SWAP_GB} GiB"
if awk "BEGIN {exit !(${MEM_GB} < 20)}"; then
  echo "WARNING: Less than 20 GiB RAM visible in WSL2. Recommended .wslconfig: memory=26GB, swap=32GB."
fi

echo "==> Installing Ubuntu 24.04 / 26.04 AOSP/PixelOS build & HyperOS unpack dependencies..."
${SUDO} apt-get update
${SUDO} DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
  android-sdk-libsparse-utils \
  bc \
  bison \
  build-essential \
  ca-certificates \
  ccache \
  cpio \
  curl \
  e2fsprogs \
  erofs-utils \
  flex \
  fontconfig \
  g++-multilib \
  gcc-multilib \
  git \
  git-lfs \
  gnupg \
  gperf \
  jq \
  lib32ncurses-dev \
  lib32z1-dev \
  libc6-dev-i386 \
  libelf-dev \
  libgl-dev \
  libncurses-dev \
  libssl-dev \
  libx11-dev \
  libxml2-utils \
  lz4 \
  openjdk-21-jdk-headless \
  p7zip-full \
  pigz \
  pngcrush \
  python-is-python3 \
  python3 \
  python3-pip \
  python3-venv \
  repo \
  rsync \
  schedtool \
  squashfs-tools \
  unzip \
  xsltproc \
  zip \
  zlib1g-dev \
  zstd

echo "==> Configuring git-lfs..."
git lfs install --skip-repo || true

echo "==> Configuring ccache (50G default)..."
ccache -M 50G >/dev/null || true

echo "==> Verifying key tools..."
for cmd in git git-lfs repo python3 java rsync simg2img fsck.erofs debugfs lz4 zstd cpio unzip ccache; do
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    echo "ERROR: Missing required tool after install: ${cmd}" >&2
    exit 1
  fi
done

cat << 'EOF'

==> Setup complete!
Recommended next checks in WSL2:
  1. Keep Android source ($SOURCE), out dir ($OUT_DIR), and unpacked stock ($STOCK_ROOT)
     on the native Linux ext4 filesystem (e.g. ~/pixelos), NOT under /mnt/c or /mnt/d
     (9P/DrvFs breaks case-sensitivity, symlinks, and slows builds dramatically).
  2. Git identity is auto-configured by the GitHub Actions workflow if unset; for manual
     local runs you can optionally set:
       git config --global user.name "Your Name"
       git config --global user.email "you@example.com"
  3. Recommended C:\Users\<You>\.wslconfig for 32GB host RAM:
       [wsl2]
       memory=24GB
       swap=32GB
       processors=16
       localhostForwarding=true

       [experimental]
       sparseVhd=true
EOF

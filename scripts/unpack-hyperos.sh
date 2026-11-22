#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Unpack a Xiaomi HyperOS fastboot package (.tgz or extracted images/ directory)
# for Redmi K70 Ultra (rothko) completely unprivileged (no sudo / loop mount needed).
#
# Output layout under --output <STOCK_ROOT>:
#   <STOCK_ROOT>/dump/          -> system, system_ext, product, vendor, odm, vendor_dlkm,
#                                  system_dlkm, recovery, apex/com.android.vndk.v34
#   <STOCK_ROOT>/artifacts/     -> boot/kernel, vendor_boot/dtb,
#                                  vendor_boot/vendor_ramdisk00-files/lib/modules,
#                                  kernel-config.txt
#   <STOCK_ROOT>/images/        -> dtbo.img (and copied/linked boot/vendor_boot)
#   <STOCK_ROOT>/bt-lib64/      -> lib64/ unpacked from com.android.bt.apex (LHDC encoders)

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TOOLS_DIR="${SCRIPT_DIR}/tools"

INPUT=""
OUTPUT=""
KEEP_INTERMEDIATE=false
FORCE=false

usage() {
  cat << EOF
Usage: $(basename "$0") --input <fastboot.tgz | fastboot_dir | images_dir> --output <stock_root> [--force] [--keep-intermediate]

Options:
  --input PATH              HyperOS fastboot .tgz/.tar.gz archive, extracted fastboot root, or images/ directory
  --output PATH             Destination stock root directory (creates dump/, artifacts/, images/, bt-lib64/)
  --force                   Overwrite an existing output directory
  --keep-intermediate       Keep temporary raw super.img and dynamic partition .img files
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --input) INPUT="$2"; shift 2 ;;
    --output) OUTPUT="$2"; shift 2 ;;
    --force) FORCE=true; shift ;;
    --keep-intermediate) KEEP_INTERMEDIATE=true; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage; exit 1 ;;
  esac
done

if [[ -z "${INPUT}" || -z "${OUTPUT}" ]]; then
  usage
  exit 1
fi

for cmd in python3 simg2img fsck.erofs debugfs lz4 cpio unzip; do
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    echo "ERROR: Required tool '${cmd}' not found. Run scripts/wsl-setup.sh first." >&2
    exit 1
  fi
done

INPUT="$(realpath "${INPUT}")"
OUTPUT="$(realpath -m "${OUTPUT}")"

if [[ -e "${OUTPUT}" ]]; then
  if [[ "${FORCE}" == true ]]; then
    rm -rf "${OUTPUT}"
  else
    echo "ERROR: Output directory already exists: ${OUTPUT} (pass --force to recreate)" >&2
    exit 1
  fi
fi

DUMP_DIR="${OUTPUT}/dump"
ARTIFACTS_DIR="${OUTPUT}/artifacts"
IMAGES_DIR="${OUTPUT}/images"
BT_LIB64_DIR="${OUTPUT}/bt-lib64"
WORK_DIR="${OUTPUT}/.work"

mkdir -p "${DUMP_DIR}" "${ARTIFACTS_DIR}" "${IMAGES_DIR}" "${BT_LIB64_DIR}" "${WORK_DIR}"

cleanup() {
  if [[ "${KEEP_INTERMEDIATE}" != true ]]; then
    rm -rf "${WORK_DIR}"
  fi
}
trap cleanup EXIT

detect_fs_type() {
  local img="$1"
  python3 - "$img" << 'PY'
import sys
with open(sys.argv[1], "rb") as f:
    # EROFS magic 0xE0F5E1E2 at offset 1024
    f.seek(1024)
    erofs = f.read(4)
    if erofs == b"\xe2\xe1\xf5\xe0":
        print("erofs")
        sys.exit(0)
    # ext2/3/4 magic 0xEF53 at offset 1080
    f.seek(1080)
    ext = f.read(2)
    if ext == b"\x53\xef":
        print("ext4")
        sys.exit(0)
print("unknown")
PY
}

is_sparse_img() {
  local img="$1"
  python3 - "$img" << 'PY'
import sys
with open(sys.argv[1], "rb") as f:
    magic = f.read(4)
sys.exit(0 if magic == b"\x3a\xff\x26\xed" else 1)
PY
}

extract_fs_image() {
  local img="$1"
  local dest="$2"
  mkdir -p "${dest}"
  local fstype
  fstype="$(detect_fs_type "${img}")"
  case "${fstype}" in
    erofs)
      echo "    Extracting EROFS $(basename "${img}") -> ${dest}"
      fsck.erofs --extract="${dest}" --force "${img}" >/dev/null
      ;;
    ext4)
      echo "    Extracting ext4 $(basename "${img}") -> ${dest}"
      debugfs -R "rdump / ${dest}" "${img}" >/dev/null 2>&1 || {
        echo "ERROR: debugfs failed to extract ${img}" >&2
        exit 1
      }
      ;;
    *)
      echo "ERROR: Unsupported filesystem type '${fstype}' for ${img}" >&2
      exit 1
      ;;
  esac
}

extract_cpio_ramdisk() {
  local ramdisk="$1"
  local dest="$2"
  mkdir -p "${dest}"
  local magic
  magic="$(python3 -c 'import sys; b=open(sys.argv[1],"rb").read(6); print(b.hex())' "${ramdisk}")"
  case "${magic}" in
    02214c18*|04224d18*)
      lz4 -d -c "${ramdisk}" | (cd "${dest}" && cpio -idmu --quiet --no-absolute-filenames)
      ;;
    1f8b*)
      gzip -dc "${ramdisk}" | (cd "${dest}" && cpio -idmu --quiet --no-absolute-filenames)
      ;;
    28b52ffd*)
      zstd -dc "${ramdisk}" | (cd "${dest}" && cpio -idmu --quiet --no-absolute-filenames)
      ;;
    303730373031*|303730373032*)
      (cd "${dest}" && cpio -idmu --quiet --no-absolute-filenames < "${ramdisk}")
      ;;
    *)
      echo "WARNING: Unknown ramdisk compression magic '${magic}' for ${ramdisk}; attempting lz4 then raw cpio..." >&2
      (lz4 -d -c "${ramdisk}" || cat "${ramdisk}") | (cd "${dest}" && cpio -idmu --quiet --no-absolute-filenames)
      ;;
  esac
}

extract_apex_payload() {
  local apex_file="$1"
  local dest="$2"
  local tmp_apex="${WORK_DIR}/apex_$(basename "${apex_file}" .apex)"
  rm -rf "${tmp_apex}"
  mkdir -p "${tmp_apex}"
  unzip -qo "${apex_file}" apex_payload.img -d "${tmp_apex}"
  extract_fs_image "${tmp_apex}/apex_payload.img" "${dest}"
  rm -rf "${tmp_apex}"
}

# ---------------------------------------------------------------------------
# 1. Locate or extract fastboot images (super.img, boot.img, vendor_boot.img, dtbo.img)
# ---------------------------------------------------------------------------
SRC_IMAGES_DIR=""
if [[ -f "${INPUT}" ]]; then
  echo "==> Extracting required fastboot images from archive: ${INPUT}"
  mkdir -p "${WORK_DIR}/archive"
  # Discover exact member paths inside the archive
  MEMBERS=()
  while IFS= read -r member; do
    case "${member}" in
      */images/super.img|images/super.img|super.img|\
      */images/boot.img|images/boot.img|boot.img|\
      */images/vendor_boot.img|images/vendor_boot.img|vendor_boot.img|\
      */images/dtbo.img|images/dtbo.img|dtbo.img)
        MEMBERS+=("${member}")
        ;;
    esac
  done < <(tar -tf "${INPUT}")

  if [[ ${#MEMBERS[@]} -lt 4 ]]; then
    echo "ERROR: Archive does not contain all required images (super.img, boot.img, vendor_boot.img, dtbo.img). Found: ${MEMBERS[*]:-none}" >&2
    exit 1
  fi
  tar -xf "${INPUT}" -C "${WORK_DIR}/archive" "${MEMBERS[@]}"
  SRC_IMAGES_DIR="$(dirname "$(find "${WORK_DIR}/archive" -name super.img -type f | head -n 1)")"
elif [[ -d "${INPUT}" ]]; then
  if [[ -f "${INPUT}/super.img" ]]; then
    SRC_IMAGES_DIR="${INPUT}"
  elif [[ -f "${INPUT}/images/super.img" ]]; then
    SRC_IMAGES_DIR="${INPUT}/images"
  else
    FOUND_SUPER="$(find "${INPUT}" -maxdepth 3 -name super.img -type f | head -n 1 || true)"
    if [[ -n "${FOUND_SUPER}" ]]; then
      SRC_IMAGES_DIR="$(dirname "${FOUND_SUPER}")"
    fi
  fi
fi

if [[ -z "${SRC_IMAGES_DIR}" ]]; then
  echo "ERROR: Could not locate super.img under ${INPUT}" >&2
  exit 1
fi

for req in super.img boot.img vendor_boot.img dtbo.img; do
  if [[ ! -f "${SRC_IMAGES_DIR}/${req}" ]]; then
    echo "ERROR: Missing required fastboot image: ${SRC_IMAGES_DIR}/${req}" >&2
    exit 1
  fi
done

echo "==> Copying dtbo.img -> ${IMAGES_DIR}/dtbo.img"
cp -f "${SRC_IMAGES_DIR}/dtbo.img" "${IMAGES_DIR}/dtbo.img"

# ---------------------------------------------------------------------------
# 2. Unpack super.img -> dynamic partitions -> EROFS/ext4 extraction
# ---------------------------------------------------------------------------
SUPER_SRC="${SRC_IMAGES_DIR}/super.img"
SUPER_RAW="${WORK_DIR}/super.raw.img"
if is_sparse_img "${SUPER_SRC}"; then
  echo "==> Converting sparse super.img -> raw image (this may take 1-2 minutes)..."
  simg2img "${SUPER_SRC}" "${SUPER_RAW}"
else
  echo "==> super.img is already raw"
  ln -s "${SUPER_SRC}" "${SUPER_RAW}"
fi

LP_DIR="${WORK_DIR}/lp"
mkdir -p "${LP_DIR}"
echo "==> Listing dynamic partitions inside super.img..."
PART_LIST="$(python3 "${TOOLS_DIR}/lpunpack.py" --list "${SUPER_RAW}")"
echo "${PART_LIST}"

PART_NAMES=(system system_ext product vendor odm vendor_dlkm system_dlkm)
LP_ARGS=()
declare -A PART_SRC_MAP=()
for base in "${PART_NAMES[@]}"; do
  if echo "${PART_LIST}" | awk -v p="${base}_a" '$1 == p && $2 > 0 {found=1} END{exit !found}'; then
    LP_ARGS+=(--partition "${base}_a")
    PART_SRC_MAP["${base}"]="${base}_a"
  elif echo "${PART_LIST}" | awk -v p="${base}" '$1 == p && $2 > 0 {found=1} END{exit !found}'; then
    LP_ARGS+=(--partition "${base}")
    PART_SRC_MAP["${base}"]="${base}"
  else
    echo "ERROR: Required non-empty dynamic partition '${base}' (or '${base}_a') not found in super.img" >&2
    exit 1
  fi
done

echo "==> Unpacking dynamic partitions from super.img..."
python3 "${TOOLS_DIR}/lpunpack.py" "${SUPER_RAW}" "${LP_DIR}" "${LP_ARGS[@]}"
if [[ "${KEEP_INTERMEDIATE}" != true ]]; then
  rm -f "${SUPER_RAW}"
fi

echo "==> Extracting partition filesystems into ${DUMP_DIR}..."
for base in "${PART_NAMES[@]}"; do
  img="${LP_DIR}/${PART_SRC_MAP[${base}]}.img"
  if [[ "${base}" == "system" ]]; then
    # Normalize System-As-Root (SAR) so STOCK_DUMP/system/ directly contains lib64/, apex/, etc.
    SYS_TMP="${WORK_DIR}/system_sar"
    extract_fs_image "${img}" "${SYS_TMP}"
    if [[ -d "${SYS_TMP}/system/lib64" || -f "${SYS_TMP}/system/build.prop" ]]; then
      mv "${SYS_TMP}/system" "${DUMP_DIR}/system"
      rm -rf "${SYS_TMP}"
    else
      mv "${SYS_TMP}" "${DUMP_DIR}/system"
    fi
  else
    extract_fs_image "${img}" "${DUMP_DIR}/${base}"
  fi
  if [[ "${KEEP_INTERMEDIATE}" != true ]]; then
    rm -f "${img}"
  fi
done

# ---------------------------------------------------------------------------
# 3. Unpack com.android.vndk.v34.apex and com.android.bt.apex
# ---------------------------------------------------------------------------
echo "==> Locating and unpacking com.android.vndk.v34.apex..."
VNDK_APEX="$(find "${DUMP_DIR}/system_ext/apex" "${DUMP_DIR}/system/apex" "${DUMP_DIR}/vendor/apex" \
  -maxdepth 2 -name 'com.android.vndk.v34*.apex' -type f 2>/dev/null | head -n 1 || true)"
if [[ -z "${VNDK_APEX}" ]]; then
  echo "ERROR: Could not find com.android.vndk.v34.apex in unpacked partitions" >&2
  exit 1
fi
extract_apex_payload "${VNDK_APEX}" "${DUMP_DIR}/apex/com.android.vndk.v34"
if [[ ! -d "${DUMP_DIR}/apex/com.android.vndk.v34/lib64" ]]; then
  echo "ERROR: Unpacked com.android.vndk.v34.apex missing lib64/" >&2
  exit 1
fi

echo "==> Locating and unpacking com.android.bt.apex (LHDC encoders)..."
BT_APEX="$(find "${DUMP_DIR}/system/apex" "${DUMP_DIR}/system_ext/apex" \
  -maxdepth 2 \( -name 'com.android.bt.apex' -o -name 'com.android.btservices.apex' \) -type f 2>/dev/null | head -n 1 || true)"
if [[ -z "${BT_APEX}" ]]; then
  echo "ERROR: Could not find com.android.bt.apex in unpacked partitions" >&2
  exit 1
fi
BT_TMP="${WORK_DIR}/bt_apex"
extract_apex_payload "${BT_APEX}" "${BT_TMP}"
if [[ ! -d "${BT_TMP}/lib64" ]]; then
  echo "ERROR: Unpacked ${BT_APEX} missing lib64/" >&2
  exit 1
fi
cp -a "${BT_TMP}/lib64/." "${BT_LIB64_DIR}/"
rm -rf "${BT_TMP}"

# ---------------------------------------------------------------------------
# 4. Unpack boot.img -> artifacts/boot/kernel + artifacts/kernel-config.txt
# ---------------------------------------------------------------------------
echo "==> Unpacking boot.img..."
python3 "${TOOLS_DIR}/unpack_bootimg.py" \
  --boot_img "${SRC_IMAGES_DIR}/boot.img" \
  --out "${ARTIFACTS_DIR}/boot" >/dev/null
python3 "${TOOLS_DIR}/extract_ikconfig.py" \
  "${ARTIFACTS_DIR}/boot/kernel" \
  "${ARTIFACTS_DIR}/kernel-config.txt"

# ---------------------------------------------------------------------------
# 5. Unpack vendor_boot.img -> dtb, vendor_ramdisk00-files, and dump/recovery
# ---------------------------------------------------------------------------
echo "==> Unpacking vendor_boot.img..."
python3 "${TOOLS_DIR}/unpack_bootimg.py" \
  --boot_img "${SRC_IMAGES_DIR}/vendor_boot.img" \
  --out "${ARTIFACTS_DIR}/vendor_boot" >/dev/null

# Identify PLATFORM (first/00) and RECOVERY fragments from ramdisk-table.json
PLATFORM_FRAG="$(python3 -c '
import json, sys
t = json.load(open(sys.argv[1]))
frags = t.get("fragments", [])
plat = [f["file"] for f in frags if f["type"] == "PLATFORM"]
print(plat[0] if plat else (frags[0]["file"] if frags else ""))
' "${ARTIFACTS_DIR}/vendor_boot/ramdisk-table.json")"

RECOVERY_FRAG="$(python3 -c '
import json, sys
t = json.load(open(sys.argv[1]))
frags = t.get("fragments", [])
rec = [f["file"] for f in frags if f["type"] == "RECOVERY"]
print(rec[0] if rec else "")
' "${ARTIFACTS_DIR}/vendor_boot/ramdisk-table.json")"

if [[ -z "${PLATFORM_FRAG}" ]]; then
  echo "ERROR: No vendor ramdisk fragment found in vendor_boot.img" >&2
  exit 1
fi

echo "==> Extracting vendor ramdisk (${PLATFORM_FRAG}) -> ${ARTIFACTS_DIR}/vendor_boot/vendor_ramdisk00-files"
extract_cpio_ramdisk \
  "${ARTIFACTS_DIR}/vendor_boot/${PLATFORM_FRAG}" \
  "${ARTIFACTS_DIR}/vendor_boot/vendor_ramdisk00-files"

if [[ -n "${RECOVERY_FRAG}" ]]; then
  echo "==> Extracting recovery ramdisk (${RECOVERY_FRAG}) -> ${DUMP_DIR}/recovery"
  extract_cpio_ramdisk \
    "${ARTIFACTS_DIR}/vendor_boot/${RECOVERY_FRAG}" \
    "${DUMP_DIR}/recovery"
else
  mkdir -p "${DUMP_DIR}/recovery"
fi

# ---------------------------------------------------------------------------
# 6. Write verification summary
# ---------------------------------------------------------------------------
BUILD_PROP_VER="$(grep -m1 '^ro\.vendor\.build\.version\.incremental=' "${DUMP_DIR}/vendor/build.prop" 2>/dev/null | cut -d= -f2- || echo "unknown")"
cat > "${OUTPUT}/unpack-summary.txt" << EOF
HyperOS unpack completed successfully.
Detected vendor incremental version: ${BUILD_PROP_VER}
STOCK_DUMP=${DUMP_DIR}
STOCK_ARTIFACTS=${ARTIFACTS_DIR}
STOCK_IMAGES=${IMAGES_DIR}
STOCK_BT_LIB64=${BT_LIB64_DIR}
EOF

echo ""
cat "${OUTPUT}/unpack-summary.txt"

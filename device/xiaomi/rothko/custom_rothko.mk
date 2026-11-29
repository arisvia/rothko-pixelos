#
# Copyright (C) 2025-2026 The LineageOS Project
# Copyright (C) 2026 PixelOS Port for Redmi K70 Ultra (rothko)
#
# SPDX-License-Identifier: Apache-2.0
#

# Inherit from those products. Most specific first.
$(call inherit-product, $(SRC_TARGET_DIR)/product/core_64_bit_only.mk)
$(call inherit-product, $(SRC_TARGET_DIR)/product/full_base_telephony.mk)

# Inherit from device makefile.
$(call inherit-product, device/xiaomi/rothko/device.mk)

# Stock MediaTek IMS and its platform-side compatibility closure.
$(call inherit-product, $(LOCAL_PATH)/ims.mk)

# PixelOS common.mk evaluates these variables at include time:
# - bootanimation_pixelos supports 720/1080/1440 (1.5K 1220p panel uses 1440p).
# - Stock Xiaomi convenience IFace HAL is shipped by vendor; suppress ParanoidSense
#   so it does not duplicate android.hardware.biometrics.face.xml.
TARGET_SCREEN_WIDTH := 1440
TARGET_PROVIDES_FACE_UNLOCK_HAL := true

# Inherit some common PixelOS stuff.
$(call inherit-product, vendor/custom/config/common_full_phone.mk)

# Product overlays are highest-priority first; retain stock geometry over common defaults.
PRODUCT_PACKAGE_OVERLAYS := $(LOCAL_PATH)/overlay $(PRODUCT_PACKAGE_OVERLAYS)

# Optional opt-in to stock Xiaomi MetokNLP network location provider (off by default;
# PixelOS uses built-in Pixel GMS for network & fused location).
ifeq ($(WITH_STOCK_METOKNLP),true)
PRODUCT_PACKAGE_OVERLAYS := $(LOCAL_PATH)/overlay-metoknlp $(PRODUCT_PACKAGE_OVERLAYS)
endif

PRODUCT_NAME := custom_rothko
PRODUCT_SYSTEM_NAME := rothko
PRODUCT_DEVICE := rothko
PRODUCT_MANUFACTURER := Xiaomi
PRODUCT_BRAND := Redmi
PRODUCT_MODEL := 2407FRK8EC

PRODUCT_GMS_CLIENTID_BASE := android-xiaomi

PRODUCT_BUILD_PROP_OVERRIDES += \
    DeviceProduct=rothko \
    BuildDesc="rothko-user 16 BP2A.250605.031.A3 OS3.0.308.0.WNNCNXM release-keys" \
    BuildFingerprint=Redmi/rothko/rothko:16/BP2A.250605.031.A3/OS3.0.308.0.WNNCNXM:user/release-keys

# The source A16/A17 Bluetooth audio HAL and the stock MTK provider use different
# session libraries. Keep only the device-specific stock-compatible module.
# Also prune legacy AOSP screensaver/bookmark packages and the redundant
# Aperture lens helper (MiuiCameraRothko overrides Aperture/Camera2 directly).
PRODUCT_PACKAGES := $(filter-out \
    audio.bluetooth.default \
    ApertureLensLauncher \
    BasicDreams \
    BookmarkProvider \
    PhotoTable \
    Stk, \
    $(PRODUCT_PACKAGES))

# Enable PixelOS Updater (net.pixelos.ota) backed by arisvia/rothko-pixelos OTA JSON
# and local update import for seamless A/B updates without touching LK/preloader.
PRODUCT_PACKAGES += \
    Updater

PRODUCT_COPY_FILES += \
    vendor/custom/config/permissions/privapp-permissions-custom.xml:$(TARGET_COPY_OUT_SYSTEM_EXT)/etc/permissions/privapp-permissions-custom.xml

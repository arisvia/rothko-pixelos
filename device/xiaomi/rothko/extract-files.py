#!/usr/bin/env -S PYTHONPATH=../../../tools/extract-utils python3
#
# SPDX-FileCopyrightText: 2024 The LineageOS Project
# SPDX-License-Identifier: Apache-2.0
#

from runtime_alias_fixup import blob_fixup_runtime_alias
from copy import deepcopy
import json
from pathlib import Path

from extract_utils.fixups_blob import blob_fixup, blob_fixups_user_type
from extract_utils.fixups_lib import lib_fixups as default_lib_fixups
from extract_utils.main import ExtractUtils, ExtractUtilsModule
from tinyxml2_isolation import blob_fixup_tinyxml2_isolation
from vibrator_instance_fixup import blob_fixup_vibrator_instance
from allocator_v2_isolation import blob_fixup_allocator_v2_isolation
from audio_param_fixup import blob_fixup_hp_impedance
from nfc_manifest_fixup import blob_fixup_nfc_manifest
from displayfeature_startup_fixup import blob_fixup_displayfeature_startup
from beauty_region_fixup import blob_fixup_beauty_gl_to_cn

namespace_imports = [
    'device/xiaomi/rothko',
    'hardware/mediatek',
    'hardware/xiaomi',
]

def lib_fixup_odm_suffix(lib, partition, *args, **kwargs):
    return f'{lib}_odm' if partition == 'odm' else None


def lib_fixup_vendor_suffix(lib, partition, *args, **kwargs):
    return f'{lib}_vendor' if partition == 'vendor' else None


def lib_fixup_stock_compat(lib, partition, *args, **kwargs):
    return f'{lib}_vendorcompat' if partition in ['vendor', 'odm'] else None


# Preserve the reviewed build module IDs; runtime aliases are applied below.
lib_fixups = {
    **default_lib_fixups,
    ('vendor.mediatek.hardware.videotelephony-V1-ndk',): lib_fixup_vendor_suffix,
    ('libmnl', 'libformatter', 'vendor.mediatek.hardware.bluetooth.audio-V1-ndk',
     'vendor.mediatek.hardware.bluetooth.audio@2.1',
     'vendor.mediatek.hardware.bluetooth.audio@2.2',
     'vendor.mediatek.hardware.netdagent@1.0',
     'android.frameworks.sensorservice-V1-ndk', 'libsensorndkbridge',
     'android.hardware.bluetooth.audio-V3-ndk',
     'android.hardware.graphics.composer3-V2-ndk',
     'android.hardware.camera.device-V2-ndk',
     'android.hardware.camera.provider-V2-ndk',
     'lib_android_keymaster_keymint_utils', 'libkeymint',
     'libkeymint_support', 'libkeymint_remote_prov_support', 'libaudiofoundation',
     'libaudioclient_aidl_conversion', 'libaudio_aidl_conversion_common_ndk',
     'libmediautils_vendor', 'libshmemcompat', 'libshmemutil',
     'av-types-aidl-cpp', 'audioclient-types-aidl-cpp',
     'libgralloctypes', 'libui',
     'libcodec2_soft_common', 'libcodec2_vndk', 'libsfplugin_ccodec_utils',
     'libstagefright_aidl_bufferpool2',
     'libcamera2ndk_vendor',
     'libcodec2_hidl@1.0', 'libcodec2_hidl@1.1', 'libcodec2_hidl@1.2',
     'libcodec2_hidl_plugin', 'libstagefright_bufferqueue_helper',
     'libomp',
     'android.hardware.graphics.allocator-V2-ndk'):
        lib_fixup_stock_compat,
    ('libmialgo_aio_seg', 'libmialgo_utils', 'libremosaic_wrapper',
     'libHISCppAlgos', 'libhis_motion_tracker', 'libhis_face_tracking'):
        lib_fixup_odm_suffix,
}

# Private fingerprint extension modules; colliding common bindings use the runtime map.
lib_fixups[(
    'vendor.xiaomi.hardware.fingerprintextension-V1-ndk',
    'com.fingerprints.extension3-V1-ndk',
)] = lib_fixup_stock_compat

# The stock audio primary imports libalsautils.so. Preserve the original
# device-tree isolation of this stock library from the AOSP implementation.
# Current ELF evidence does not justify the old KeyMint/composer interface
# replacements or speculative shim additions.
blob_fixups: blob_fixups_user_type = {
    # This stock system-side ISP binding does not import any graphics common
    # V6 symbols (including weak imports); its parcelables use common V2.
    # Remove only the unused NEEDED edge, avoiding a V6/V7 mixed AIDL graph
    # through the A16 system libui. The vendor-side binding is unchanged.
    'system_ext/lib64/vendor.mediatek.hardware.camera.isphal-V1-ndk.so': blob_fixup()
        .remove_needed('android.hardware.graphics.common-V6-ndk.so'),
    # The API 34 foundation must coexist with the current source vendor library.
    # This list comes from rothko DT_NEEDED, including the extracted VNDK helper.
    (
        'vendor/lib64/hw/sensors.mediatek.V2.0.so',
        'vendor/lib64/libaudio_aidl_conversion_common_ndk.so',
        'vendor/lib64/libaudioclient_aidl_conversion.so',
        'vendor/lib64/libcodec2_mtk_c2store.so',
        'vendor/lib64/libcodec2_mtk_vdec.so',
        'vendor/lib64/libcodec2_mtk_venc.so',
        'vendor/lib64/libcodec2_soft_common.so',
        'vendor/lib64/libcodec2_soft_mtk_alacdec.so',
        'vendor/lib64/libcodec2_soft_mtk_imaadpcmdec.so',
        'vendor/lib64/libcodec2_soft_mtk_mp3dec.so',
        'vendor/lib64/libcodec2_soft_mtk_msadpcmdec.so',
        'vendor/lib64/libcodec2_vndk.so',
        'vendor/lib64/libcodec2_vpp_AIMEMC_plugin.so',
        'vendor/lib64/libcodec2_vpp_AISR_plugin.so',
        'vendor/lib64/libcodec2_vpp_fa_plugin.so',
        'vendor/lib64/libcodec2_vpp_frc_plugin.so',
        'vendor/lib64/libcodec2_vpp_qt_plugin.so',
        'vendor/lib64/libcodec2_vpp_rs_plugin.so',
        'vendor/lib64/libmisoundfx_ext.so',
        'vendor/lib64/soundfx/libswspatializer.so',
        'vendor/lib64/libswspatializer_ext.so',
        'vendor/lib64/libdlbpreg.so',
        'vendor/lib64/libsfplugin_ccodec_utils.so',
        'vendor/lib64/libstagefright_bufferqueue_helper.so',
    ): blob_fixup()
        .replace_needed('libstagefright_foundation.so', 'libstagefright_foundation-v34.so'),
    'vendor/lib64/hw/audio.primary.mediatek.so': blob_fixup()
        .replace_needed('libalsautils.so', 'libalsautils-v34.so'),
}

# Keep stock and current source providers at distinct install paths. The map
# records rothko's own direct ELF consumers, not another device's library list.
runtime_compat = json.loads(
    Path(__file__).with_name('stock-runtime-compat.json').read_text()
)
runtime_destinations = {
    row['old_destination']: row['destination']
    for row in runtime_compat['libraries']
}
runtime_modules = {
    row['new_soname'][:-3]: row['module']
    for row in runtime_compat['libraries']
}

# The runtime map also names source providers that replaced old stock clients.


def lib_fixup_runtime_compat(lib, partition, *args, **kwargs):
    return runtime_modules[lib] if partition in ['vendor', 'odm'] else None


lib_fixups[tuple(runtime_modules)] = lib_fixup_runtime_compat
separate_fixups = {}
for paths, fixup in blob_fixups.items():
    for target in (paths if isinstance(paths, tuple) else (paths,)):
        separate_fixups[runtime_destinations.get(target, target)] = deepcopy(fixup)
section_order_aliases = {
    row['old_soname']: row
    for row in runtime_compat['libraries']
    if row.get('preserve_section_order', False)
}
section_order_targets = {
    row['destination']: row['new_soname']
    for row in section_order_aliases.values()
}
for target, replacements in runtime_compat['consumers'].items():
    fixup = separate_fixups.setdefault(target, blob_fixup())
    for old, new in replacements.items():
        if old not in section_order_aliases:
            fixup.replace_needed(old, new)
    if any(old in section_order_aliases for old in replacements):
        section_order_targets.setdefault(target, None)
for target, soname in section_order_targets.items():
    replacements = {
        old: new
        for old, new in runtime_compat['consumers'].get(target, {}).items()
        if old in section_order_aliases
    }
    separate_fixups.setdefault(target, blob_fixup()).call(
        blob_fixup_runtime_alias, soname, replacements, need_tmp_dir=False,
    )
for target in runtime_compat.get('symbol_namespace_isolation', {}).get('targets', []):
    separate_fixups.setdefault(target, blob_fixup()).call(
        blob_fixup_tinyxml2_isolation, need_tmp_dir=False,
    )
for target in runtime_compat.get('allocator_v2_symbol_isolation', {}).get('targets', []):
    separate_fixups.setdefault(target, blob_fixup()).call(
        blob_fixup_allocator_v2_isolation, need_tmp_dir=False,
    )
# Apply only the symbol/dependency corrections observed in normal ELF checks.
symbol_compat = json.loads(
    Path(__file__).with_name('stock-symbol-compat.json').read_text()
)
for target, changes in symbol_compat['files'].items():
    fixup = separate_fixups.setdefault(target, blob_fixup())
    if changes.get('preserve_section_order', False):
        fixup.call(
            blob_fixup_runtime_alias, None, {},
            add_needed=changes.get('add_needed', []), need_tmp_dir=False,
        )
    else:
        for library in changes.get('add_needed', []):
            fixup.add_needed(library)
    for symbol in changes.get('clear_symbol_versions', []):
        fixup.clear_symbol_version(symbol)
separate_fixups[
    'vendor/etc/init/android.hardware.sensors-service-multihal-rothko.rc'
] = blob_fixup().regex_replace(
    r'/vendor/bin/hw/android\.hardware\.sensors-service\.multihal(?=\s|$)',
    '/vendor/bin/hw/android.hardware.sensors-service.multihal-rothko',
)
# Stock param_id=7 lacks its closing tag; keep every original parameter value.
separate_fixups['vendor/etc/audio_param/HpImpedance_AudioParam.xml'] = (
    blob_fixup().call(blob_fixup_hp_impedance, need_tmp_dir=False)
)
# Retain the stock THP HAL and its boot/DAC actions. The auxiliary debug
# services/scripts are not part of the selected algorithm closure.
separate_fixups['odm/etc/init/vendor.xiaomi.hw.touchfeature-service.rc'] = (
    blob_fixup()
        .regex_replace(r'\nservice toucheventcheck[\s\S]*\Z', '\n')
        .regex_replace(r'(?m)^    (?:wait /dev/kmsg|start touch-kmsg-init-sh)\n', '')
)
# Stock main appends the suffix at .rodata 0x7e9b with append(const char*)
# at 0xf4e4, then registers that IVibrator binder at 0xf564. Keep its
# attached vendor IVibratorExt descriptor and all executable bytes intact.
separate_fixups['odm/bin/hw/vendor.xiaomi.hardware.vibratorfeature.service'] = (
    blob_fixup().call(blob_fixup_vibrator_instance)
)
separate_fixups['odm/etc/vintf/manifest/vendor.xiaomi.hardware.vibratorfeature.service.xml'] = (
    blob_fixup().regex_replace('IVibrator/vibratorfeature', 'IVibrator/default')
)
# No Dolby Codec2 service is selected by this product. A ghost instance
# blocks MediaCodecList and the StorageManager system-ready handler.
separate_fixups['vendor/etc/vintf/manifest/manifest_media_c2_V1_2_default.xml'] = (
    blob_fixup().regex_replace(
        r'(?m)^[ \t]*<fqname>@1\.0::IComponentStore/dolby</fqname>\r?\n', ''
    )
)
# Keep the stock Novatek service definition and chip parameters. Until the
# complete hardware path is verified, only an explicit diagnostic start runs it.
# The dedicated ueventd rule supplies system ownership; init keeps that DAC.
separate_fixups['odm/etc/init/vendor.novatek.hardware.visdisplaysrv-service.rc'] = (
    blob_fixup()
        .regex_replace(r'\r\n', '\n')
        .regex_replace(r'(?m)^    ##disabled\r?$', '    disabled')
        .regex_replace('chmod 0666 /dev/vis_display_spidev', 'chmod 0660 /dev/vis_display_spidev')
)
separate_fixups['vendor/bin/hw/vendor.xiaomi.hardware.displayfeature_aidl-service'] = (
    blob_fixup().call(blob_fixup_displayfeature_startup, need_tmp_dir=False)
)
blob_fixups = separate_fixups

# The camera HAL publishes the beauty scene table from the global file on this
# device; carry the China scene keys so the stock camera's beauty panel works.
blob_fixups['odm/etc/camera/beauty/beauty_config_gl.json'] = (
    blob_fixup().call(blob_fixup_beauty_gl_to_cn, need_tmp_dir=False)
)

# Source and Soong-processed installed forms must regenerate the same fragment.
blob_fixups['vendor/etc/vintf/manifest/nfc-service-tms.xml'] = (
    blob_fixup().call(blob_fixup_nfc_manifest, need_tmp_dir=False)
)

module = ExtractUtilsModule(
    'rothko',
    'xiaomi',
    blob_fixups=blob_fixups,
    lib_fixups=lib_fixups,
    namespace_imports=namespace_imports,
)

if __name__ == '__main__':
    ExtractUtils.device(module).run()

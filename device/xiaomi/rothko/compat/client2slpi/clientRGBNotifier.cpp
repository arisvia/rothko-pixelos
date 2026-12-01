//
// Copyright (C) 2026 The LineageOS Project
//
// SPDX-License-Identifier: Apache-2.0
//
// No-op shim for Xiaomi's HWC CWB notifier (odm/lib64/libclient2slpi.notifier.so).
// The stock library spawns a 200 ms polling thread trying to bind
// vendor.xiaomi.sensor.citsensorservice.ICitSensorService/default, which is
// absent without the factory CIT HIDL sensor daemon. Keeping the exact RefBase
// ABI (sizeof == 16) satisfies hwcomposer.mtk_common.so with zero background CPU
// or log spam.

#include <utils/RefBase.h>

class clientRGBNotifier : public android::RefBase {
public:
    clientRGBNotifier();
    ~clientRGBNotifier() override;
    void SendFrameUpdateSingnal(bool enable);
};

static_assert(sizeof(clientRGBNotifier) == sizeof(android::RefBase),
              "clientRGBNotifier ABI size must match hwcomposer operator new(0x10)");

clientRGBNotifier::clientRGBNotifier() = default;

clientRGBNotifier::~clientRGBNotifier() = default;

void clientRGBNotifier::SendFrameUpdateSingnal(bool /*enable*/) {}

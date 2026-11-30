/*
 * Copyright (C) 2026 The LineageOS Project
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <algorithm>
#include <charconv>
#include <cstdint>
#include <string>

#include <android-base/file.h>
#include <android-base/logging.h>
#include <android-base/strings.h>
#include <android/binder_interface_utils.h>
#include <health-impl/Health.h>
#include <health/utils.h>

#ifndef CHARGER_FORCE_NO_UI
#define CHARGER_FORCE_NO_UI 0
#endif

#if !CHARGER_FORCE_NO_UI
#include <health-impl/ChargerUtils.h>
#endif

using aidl::android::hardware::health::BatteryStatus;
using aidl::android::hardware::health::HalHealthLoop;
using aidl::android::hardware::health::Health;
using aidl::android::hardware::health::HealthInfo;

#if !CHARGER_FORCE_NO_UI
using aidl::android::hardware::health::charger::ChargerCallback;
using aidl::android::hardware::health::charger::ChargerModeMain;
#endif

static constexpr const char* gInstanceName = "default";
static constexpr std::string_view gChargerArg{"--charger"};

namespace aidl::android::hardware::health {

namespace {

constexpr char kUsbRealType[] = "/sys/class/power_supply/usb/real_type";
constexpr char kUsbPowerMax[] = "/sys/class/power_supply/usb/power_max";
constexpr char kUsbApdoMax[] = "/sys/class/power_supply/usb/apdo_max";
constexpr char kUsbQuickChargeType[] = "/sys/class/power_supply/usb/quick_charge_type";
constexpr char kBypassChargingNode[] = "/sys/class/power_supply/battery/night_charging";
constexpr char kPdSourcePdo[] = "/sys/devices/platform/pd-adapter/Charging_Adapter/pd_adapter/pdo";
constexpr int kMaxSourcePdos = 7;
constexpr int kMaxReasonableWatts = 240;

bool ReadSysfsInt(const char* path, int* value) {
    std::string data;
    if (!::android::base::ReadFileToString(path, &data)) {
        return false;
    }
    data = ::android::base::Trim(data);
    int parsed = 0;
    const auto [end, error] = std::from_chars(data.data(), data.data() + data.size(), parsed, 10);
    if (error != std::errc() || end != data.data() + data.size()) {
        return false;
    }
    *value = parsed;
    return true;
}

bool IsUsbPdConnected() {
    std::string type;
    return ::android::base::ReadFileToString(kUsbRealType, &type) &&
           ::android::base::Trim(type) == "USB_PD";
}

void UpdateUsbPdChargingCapability(HealthInfo& info) {
    if (!(info.chargerAcOnline || info.chargerUsbOnline) ||
        info.batteryStatus != BatteryStatus::CHARGING || !IsUsbPdConnected()) {
        return;
    }

    int bestMillivolts = 0;
    int bestMilliamps = 0;
    for (int index = 1; index <= kMaxSourcePdos; ++index) {
        std::string data;
        if (!::android::base::ReadFileToString(kPdSourcePdo + std::to_string(index), &data)) {
            break;
        }
        data = ::android::base::Trim(data);
        uint32_t pdo = 0;
        const auto [end, error] = std::from_chars(data.data(), data.data() + data.size(), pdo, 16);
        if (error != std::errc() || end != data.data() + data.size() || pdo == 0) {
            break;
        }

        // USB PD Source PDOs: fixed supply or programmable power supply (PPS).
        // Keep voltage and current from the same PDO.
        const uint32_t type = pdo >> 30;
        int millivolts;
        int milliamps;
        if (type == 0) {
            millivolts = ((pdo >> 10) & 0x3ff) * 50;
            milliamps = (pdo & 0x3ff) * 10;
        } else if (type == 3 && ((pdo >> 28) & 0x3) == 0) {
            millivolts = ((pdo >> 17) & 0xff) * 100;
            milliamps = (pdo & 0x7f) * 50;
        } else {
            continue;
        }
        if (millivolts * milliamps > bestMillivolts * bestMilliamps) {
            bestMillivolts = millivolts;
            bestMilliamps = milliamps;
        }
    }

    // The primary_chg supply can retain its BC1.2 limits after PD has connected.
    // Replace those limits only with a better capability from the current source.
    const int64_t reportedPower = static_cast<int64_t>(info.maxChargingVoltageMicrovolts) *
                                  info.maxChargingCurrentMicroamps;
    const int64_t pdPower = static_cast<int64_t>(bestMillivolts) * bestMilliamps * 1000000;
    if (pdPower > 0 && pdPower > reportedPower && IsUsbPdConnected()) {
        info.maxChargingVoltageMicrovolts = bestMillivolts * 1000;
        info.maxChargingCurrentMicroamps = bestMilliamps * 1000;
    }
}

void UpdateXiaomiFastChargingCapability(HealthInfo& info) {
    if (!(info.chargerAcOnline || info.chargerUsbOnline) ||
        info.batteryStatus != BatteryStatus::CHARGING) {
        return;
    }

    int powerMaxWatts = 0;
    int apdoMaxWatts = 0;
    int quickChargeType = 0;
    ReadSysfsInt(kUsbPowerMax, &powerMaxWatts);
    ReadSysfsInt(kUsbApdoMax, &apdoMaxWatts);
    ReadSysfsInt(kUsbQuickChargeType, &quickChargeType);

    int negotiatedWatts = std::max(powerMaxWatts, apdoMaxWatts);
    if (negotiatedWatts < 0 || negotiatedWatts > kMaxReasonableWatts) {
        negotiatedWatts = 0;
    }

    // Fall back to a conservative 18W fast-charge floor only when the Xiaomi
    // charger driver reports active quick charging without a wattage figure.
    if (negotiatedWatts == 0 && quickChargeType >= 1) {
        negotiatedWatts = 18;
    }
    if (negotiatedWatts <= 0) {
        return;
    }

    const int64_t reportedPower = static_cast<int64_t>(info.maxChargingVoltageMicrovolts) *
                                  info.maxChargingCurrentMicroamps;
    const int64_t negotiatedPower =
            static_cast<int64_t>(negotiatedWatts) * 1000000LL * 1000000LL;
    if (negotiatedPower <= reportedPower) {
        return;
    }

    // Map Xiaomi adapter wattage tiers to matching nominal V/I pairs:
    // >=60W (67W/90W/120W HyperCharge) -> 20V, >=27W (33W/55W) -> 11V, else 9V.
    const int volts = (negotiatedWatts >= 60) ? 20 : (negotiatedWatts >= 27 ? 11 : 9);
    info.maxChargingVoltageMicrovolts = volts * 1000000;
    info.maxChargingCurrentMicroamps =
            static_cast<int>((static_cast<int64_t>(negotiatedWatts) * 1000000LL) / volts);
}

}  // namespace

class RothkoHealth : public Health {
  public:
    using Health::Health;

  protected:
    void UpdateHealthInfo(HealthInfo* health_info) override {
        int bypassEnabled = 0;
        if ((health_info->chargerAcOnline || health_info->chargerUsbOnline) &&
            health_info->batteryStatus == BatteryStatus::CHARGING &&
            ReadSysfsInt(kBypassChargingNode, &bypassEnabled) && bypassEnabled != 0) {
            health_info->batteryStatus = BatteryStatus::NOT_CHARGING;
        }

        UpdateUsbPdChargingCapability(*health_info);
        UpdateXiaomiFastChargingCapability(*health_info);

        if (health_info->batteryLevel >= 100 ||
            health_info->batteryStatus == BatteryStatus::FULL) {
            health_info->batteryChargeTimeToFullNowSeconds = 0;
            return;
        }

        // mt6375-battery.ko computes TIME_TO_FULL_NOW from
        // GAUGE_PROP_AVERAGE_CURRENT. The rothko gauge reports an invalid
        // average (~6 mA) and an instantaneous value that alternates around
        // zero, so neither source can provide a trustworthy estimate here.
        // Report unsupported and let BatteryStats learn the rate from observed
        // charge-level changes instead of publishing a made-up number.
        health_info->batteryChargeTimeToFullNowSeconds =
                HealthInfo::BATTERY_CHARGE_TIME_TO_FULL_NOW_SECONDS_UNSUPPORTED;
    }
};

#if !CHARGER_FORCE_NO_UI
class ChargerCallbackImpl : public ChargerCallback {
  public:
    using ChargerCallback::ChargerCallback;
    bool ChargerEnableSuspend() override { return true; }
};
#endif

}  // namespace aidl::android::hardware::health

int main(int argc, char** argv) {
#ifdef __ANDROID_RECOVERY__
    android::base::InitLogging(argv, android::base::KernelLogger);
#endif

    auto config = std::make_unique<healthd_config>();
    ::android::hardware::health::InitHealthdConfig(config.get());
    auto binder = ndk::SharedRefBase::make<aidl::android::hardware::health::RothkoHealth>(
            gInstanceName, std::move(config));

    if (argc >= 2 && argv[1] == gChargerArg) {
#if !CHARGER_FORCE_NO_UI
        return ChargerModeMain(
                binder,
                std::make_shared<aidl::android::hardware::health::ChargerCallbackImpl>(binder));
#endif

        LOG(INFO) << "Starting charger mode without UI.";
    } else {
        LOG(INFO) << "Starting health HAL.";
    }

    auto hal_health_loop = std::make_shared<HalHealthLoop>(binder, binder);
    return hal_health_loop->StartLoop();
}

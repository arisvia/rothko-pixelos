// SPDX-License-Identifier: Apache-2.0
package org.lineageos.rothko.charging

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import android.os.SystemProperties
import android.service.quicksettings.TileService

object BypassChargingController {
    private const val PROP_BYPASS_CHARGE = "sys.rothko.bypass_charge"

    fun isEnabled(): Boolean = SystemProperties.getBoolean(PROP_BYPASS_CHARGE, false)

    fun setEnabled(context: Context, enabled: Boolean) {
        SystemProperties.set(PROP_BYPASS_CHARGE, if (enabled) "true" else "false")
        TileService.requestListeningState(
            context.applicationContext,
            ComponentName(context.applicationContext, BypassChargingTileService::class.java),
        )
    }

    fun isPluggedIn(context: Context): Boolean {
        val intent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        return (intent?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0) != 0
    }
}

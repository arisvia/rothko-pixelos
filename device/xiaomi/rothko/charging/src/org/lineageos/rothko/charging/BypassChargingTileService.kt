// SPDX-License-Identifier: Apache-2.0
package org.lineageos.rothko.charging

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService

class BypassChargingTileService : TileService() {
    private var receiverRegistered = false

    private val batteryReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            updateTile()
        }
    }

    override fun onStartListening() {
        super.onStartListening()
        if (!receiverRegistered) {
            registerReceiver(batteryReceiver, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
            receiverRegistered = true
        }
        updateTile()
    }

    override fun onStopListening() {
        if (receiverRegistered) {
            unregisterReceiver(batteryReceiver)
            receiverRegistered = false
        }
        super.onStopListening()
    }

    override fun onClick() {
        super.onClick()
        BypassChargingController.setEnabled(this, !BypassChargingController.isEnabled())
        updateTile()
    }

    private fun updateTile() {
        val tile = qsTile ?: return
        val enabled = BypassChargingController.isEnabled()
        val plugged = BypassChargingController.isPluggedIn(this)
        tile.state = if (enabled) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
        tile.label = getString(R.string.bypass_charging_title)
        tile.subtitle = when {
            enabled && plugged -> getString(R.string.bypass_charging_tile_active)
            enabled -> getString(R.string.bypass_charging_tile_waiting)
            else -> getString(R.string.bypass_charging_tile_off)
        }
        tile.updateTile()
    }
}

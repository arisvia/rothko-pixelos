// SPDX-License-Identifier: Apache-2.0
package org.lineageos.rothko.charging

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Bundle
import androidx.preference.Preference
import com.android.settingslib.collapsingtoolbar.CollapsingToolbarBaseActivity
import com.android.settingslib.widget.MainSwitchPreference
import com.android.settingslib.widget.SettingsBasePreferenceFragment

class BypassChargingActivity : CollapsingToolbarBaseActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) {
            supportFragmentManager.beginTransaction()
                .replace(
                    com.android.settingslib.collapsingtoolbar.R.id.content_frame,
                    BypassChargingFragment(),
                )
                .commit()
        }
    }
}

class BypassChargingFragment : SettingsBasePreferenceFragment() {
    private lateinit var mainSwitch: MainSwitchPreference
    private lateinit var statusPref: Preference

    private val batteryReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            updateUi()
        }
    }

    override fun onCreatePreferences(savedInstanceState: Bundle?, rootKey: String?) {
        setPreferencesFromResource(R.xml.bypass_charging_settings, rootKey)
        mainSwitch = findPreference("bypass_enabled")!!
        statusPref = findPreference("bypass_status")!!

        mainSwitch.setOnPreferenceChangeListener { _, newValue ->
            BypassChargingController.setEnabled(requireContext(), newValue as Boolean)
            updateUi()
            true
        }
    }

    override fun onStart() {
        super.onStart()
        requireContext().registerReceiver(
            batteryReceiver,
            IntentFilter(Intent.ACTION_BATTERY_CHANGED),
        )
        updateUi()
    }

    override fun onStop() {
        requireContext().unregisterReceiver(batteryReceiver)
        super.onStop()
    }

    private fun updateUi() {
        val enabled = BypassChargingController.isEnabled()
        val plugged = BypassChargingController.isPluggedIn(requireContext())
        mainSwitch.isChecked = enabled
        statusPref.summary = when {
            enabled && plugged -> getString(R.string.bypass_charging_status_active)
            enabled -> getString(R.string.bypass_charging_status_waiting)
            else -> getString(R.string.bypass_charging_status_off)
        }
    }
}

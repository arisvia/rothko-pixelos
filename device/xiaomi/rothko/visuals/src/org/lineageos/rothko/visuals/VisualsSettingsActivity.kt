// SPDX-License-Identifier: Apache-2.0
package org.lineageos.rothko.visuals

import android.os.Bundle
import android.provider.Settings
import androidx.preference.ListPreference
import androidx.preference.SwitchPreferenceCompat
import com.android.settingslib.collapsingtoolbar.CollapsingToolbarBaseActivity
import com.android.settingslib.widget.SettingsBasePreferenceFragment

class VisualsSettingsActivity : CollapsingToolbarBaseActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (savedInstanceState == null) {
            supportFragmentManager.beginTransaction()
                .replace(
                    com.android.settingslib.collapsingtoolbar.R.id.content_frame,
                    VisualsSettingsFragment(),
                )
                .commit()
        }
    }
}

class VisualsSettingsFragment : SettingsBasePreferenceFragment() {

    private lateinit var islandMaster: SwitchPreferenceCompat
    private lateinit var islandSubPrefs: List<SwitchPreferenceCompat>
    private lateinit var glassStyle: ListPreference
    private lateinit var glassSubPrefs: List<SwitchPreferenceCompat>

    override fun onCreatePreferences(savedInstanceState: Bundle?, rootKey: String?) {
        setPreferencesFromResource(R.xml.visuals_settings, rootKey)

        islandMaster = bindBoolPref(KEY_ISLAND_ENABLED, defaultValue = true) {
            updateDependencies()
        }
        islandSubPrefs = listOf(
            bindBoolPref(KEY_ISLAND_MEDIA, defaultValue = true),
            bindBoolPref(KEY_ISLAND_CHARGING, defaultValue = true),
            bindBoolPref(KEY_ISLAND_BLUETOOTH, defaultValue = true),
            bindBoolPref(KEY_ISLAND_ONGOING, defaultValue = true),
            bindBoolPref(KEY_ISLAND_NOTIFICATIONS, defaultValue = true),
            bindBoolPref(KEY_ISLAND_LOCKSCREEN, defaultValue = true),
        )

        glassStyle = findPreference<ListPreference>(KEY_GLASS_STYLE)!!.apply {
            setOnPreferenceChangeListener { _, newValue ->
                val intValue = (newValue as String).toIntOrNull() ?: DEFAULT_GLASS_STYLE
                Settings.Secure.putInt(requireContext().contentResolver, KEY_GLASS_STYLE, intValue)
                value = intValue.toString()
                summary = entry
                updateDependencies()
                true
            }
        }
        glassSubPrefs = listOf(
            bindBoolPref(KEY_GLASS_ISLAND, defaultValue = true),
            bindBoolPref(KEY_GLASS_VOLUME, defaultValue = true),
            bindBoolPref(KEY_GLASS_QS, defaultValue = true),
            bindBoolPref(KEY_GLASS_NOTIFICATIONS, defaultValue = true),
        )
    }

    override fun onStart() {
        super.onStart()
        syncFromSettings()
    }

    private fun bindBoolPref(
        key: String,
        defaultValue: Boolean,
        onChanged: ((Boolean) -> Unit)? = null,
    ): SwitchPreferenceCompat {
        val pref = findPreference<SwitchPreferenceCompat>(key)!!
        pref.isChecked = readBool(key, defaultValue)
        pref.setOnPreferenceChangeListener { _, newValue ->
            val enabled = newValue as Boolean
            Settings.Secure.putInt(requireContext().contentResolver, key, if (enabled) 1 else 0)
            pref.isChecked = enabled
            onChanged?.invoke(enabled)
            true
        }
        return pref
    }

    private fun syncFromSettings() {
        islandMaster.isChecked = readBool(KEY_ISLAND_ENABLED, true)
        islandSubPrefs.forEach { pref ->
            pref.isChecked = readBool(pref.key, true)
        }
        val styleVal = Settings.Secure.getInt(
            requireContext().contentResolver,
            KEY_GLASS_STYLE,
            DEFAULT_GLASS_STYLE,
        ).coerceIn(0, 2)
        glassStyle.value = styleVal.toString()
        glassStyle.summary = glassStyle.entry
        glassSubPrefs.forEach { pref ->
            pref.isChecked = readBool(pref.key, true)
        }
        updateDependencies()
    }

    private fun updateDependencies() {
        val islandOn = islandMaster.isChecked
        islandSubPrefs.forEach { it.isEnabled = islandOn }

        val glassOn = (glassStyle.value?.toIntOrNull() ?: DEFAULT_GLASS_STYLE) != 0
        glassSubPrefs.forEach { pref ->
            pref.isEnabled = if (pref.key == KEY_GLASS_ISLAND) glassOn && islandOn else glassOn
        }
    }

    private fun readBool(key: String, defaultValue: Boolean): Boolean {
        val defInt = if (defaultValue) 1 else 0
        return Settings.Secure.getInt(requireContext().contentResolver, key, defInt) != 0
    }

    companion object {
        const val KEY_ISLAND_ENABLED = "rothko_dynamic_island_enabled"
        const val KEY_ISLAND_MEDIA = "rothko_dynamic_island_media"
        const val KEY_ISLAND_CHARGING = "rothko_dynamic_island_charging"
        const val KEY_ISLAND_BLUETOOTH = "rothko_dynamic_island_bluetooth"
        const val KEY_ISLAND_ONGOING = "rothko_dynamic_island_ongoing"
        const val KEY_ISLAND_NOTIFICATIONS = "rothko_dynamic_island_notifications"
        const val KEY_ISLAND_LOCKSCREEN = "rothko_dynamic_island_lockscreen"

        const val KEY_GLASS_STYLE = "rothko_liquid_glass_style"
        const val KEY_GLASS_ISLAND = "rothko_liquid_glass_island"
        const val KEY_GLASS_VOLUME = "rothko_liquid_glass_volume"
        const val KEY_GLASS_QS = "rothko_liquid_glass_qs"
        const val KEY_GLASS_NOTIFICATIONS = "rothko_liquid_glass_notifications"

        const val DEFAULT_GLASS_STYLE = 2
    }
}

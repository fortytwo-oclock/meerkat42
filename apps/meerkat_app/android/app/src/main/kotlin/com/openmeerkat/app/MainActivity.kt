package com.openmeerkat.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.NotificationManager
import android.content.Context
import android.content.Intent
import android.content.RestrictionsManager
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationManager
import android.net.Uri
import android.os.Build
import android.os.CancellationSignal
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.atomic.AtomicBoolean

class MainActivity : FlutterActivity() {
    companion object {
        private const val MANAGED_CONFIG_CHANNEL = "com.fortytwooclock.meerkat/managed_config"
        private const val LOCATION_CHANNEL = "com.fortytwooclock.meerkat/location"
        private const val BG_MONITOR_CHANNEL = "com.fortytwooclock.meerkat/background_monitor"
        private const val AUTH_BROWSER_CHANNEL = "com.fortytwooclock.meerkat/auth_browser"
        private const val LOCATION_PERMISSION_REQUEST_CODE = 4242
        private const val BG_LOCATION_PERMISSION_REQUEST_CODE = 4243
        private const val NOTIFICATION_PERMISSION_REQUEST_CODE = 4244
    }

    private var pendingLocationResult: MethodChannel.Result? = null
    private var pendingBgLocationResult: MethodChannel.Result? = null
    private var pendingNotifResult: MethodChannel.Result? = null

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            MANAGED_CONFIG_CHANNEL
        ).setMethodCallHandler { call, result ->
            if (call.method == "getManagedConfig") {
                val mgr = getSystemService(Context.RESTRICTIONS_SERVICE) as? RestrictionsManager
                val bundle = mgr?.applicationRestrictions
                if (bundle == null || bundle.isEmpty) {
                    result.success(null)
                } else {
                    val map = HashMap<String, Any?>()
                    for (key in bundle.keySet()) {
                        @Suppress("DEPRECATION")
                        map[key] = bundle.get(key)
                    }
                    result.success(map)
                }
            } else {
                result.notImplemented()
            }
        }

        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            LOCATION_CHANNEL
        ).setMethodCallHandler { call, result ->
            if (call.method == "requestAndGetLocation") {
                val requestPermission = call.argument<Boolean>("request_permission") ?: false
                handleLocationRequest(requestPermission, result)
            } else {
                result.notImplemented()
            }
        }

        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            BG_MONITOR_CHANNEL
        ).setMethodCallHandler { call, result ->
            handleBackgroundMonitorCall(call, result)
        }

        MethodChannel(
            flutterEngine.dartExecutor.binaryMessenger,
            AUTH_BROWSER_CHANNEL
        ).setMethodCallHandler { call, result ->
            if (call.method == "openAuthSession") {
                val url = call.argument<String>("url")
                if (url.isNullOrBlank()) {
                    result.error("INVALID_URL", "Missing auth URL", null)
                } else {
                    try {
                        val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url))
                        startActivity(intent)
                        result.success(mapOf("opened" to true))
                    } catch (e: Exception) {
                        result.error("BROWSER_ERROR", e.message ?: "Unable to open browser", null)
                    }
                }
            } else {
                result.notImplemented()
            }
        }
    }

    override fun onStop() {
        super.onStop()
        if (BackgroundMonitorStore.isEnabled(applicationContext)) {
            BackgroundMonitorStore.scheduleJob(applicationContext)
            BackgroundMonitorStore.sendCheckinAsync(applicationContext, "android-enter-background")
        }
    }

    private fun handleBackgroundMonitorCall(call: MethodCall, result: MethodChannel.Result) {
        when (call.method) {
            "getStatus" -> result.success(buildBackgroundStatusMap())

            "configure" -> {
                val editor = BackgroundMonitorStore.prefs(applicationContext).edit()
                call.argument<Boolean>("enabled")?.let {
                    editor.putBoolean(BackgroundMonitorStore.KEY_ENABLED, it)
                }
                call.argument<Boolean>("include_location")?.let {
                    editor.putBoolean(BackgroundMonitorStore.KEY_INCLUDE_LOCATION, it)
                }
                call.argument<String>("hub_base_url")?.let {
                    editor.putString(BackgroundMonitorStore.KEY_HUB_BASE_URL, it)
                }
                call.argument<String>("auth_token")?.let {
                    editor.putString(BackgroundMonitorStore.KEY_AUTH_TOKEN, it)
                }
                call.argument<String>("node_id")?.let {
                    editor.putString(BackgroundMonitorStore.KEY_NODE_ID, it)
                }
                call.argument<String>("client_group")?.let {
                    editor.putString(BackgroundMonitorStore.KEY_CLIENT_GROUP, it)
                }
                call.argument<String>("hostname")?.let {
                    editor.putString(BackgroundMonitorStore.KEY_HOSTNAME, it)
                }
                editor.apply()

                if (BackgroundMonitorStore.isEnabled(applicationContext)) {
                    BackgroundMonitorStore.scheduleJob(applicationContext)
                } else {
                    BackgroundMonitorStore.cancelJob(applicationContext)
                }
                result.success(buildBackgroundStatusMap())
            }

            "requestLocationPermission", "requestLocationAlways" -> {
                if (hasLocationPermission()) {
                    result.success(buildBackgroundStatusMap())
                    return
                }
                if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) {
                    result.success(buildBackgroundStatusMap())
                    return
                }
                pendingBgLocationResult?.success(buildBackgroundStatusMap())
                pendingBgLocationResult = result
                requestPermissions(
                    arrayOf(
                        Manifest.permission.ACCESS_FINE_LOCATION,
                        Manifest.permission.ACCESS_COARSE_LOCATION
                    ),
                    BG_LOCATION_PERMISSION_REQUEST_CODE
                )
            }

            "requestNotifications" -> {
                if (hasNotificationPermission()) {
                    result.success(true)
                    return
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    pendingNotifResult?.success(false)
                    pendingNotifResult = result
                    requestPermissions(
                        arrayOf(Manifest.permission.POST_NOTIFICATIONS),
                        NOTIFICATION_PERMISSION_REQUEST_CODE
                    )
                } else {
                    openAppDetailsSettings()
                    result.success(hasNotificationPermission())
                }
            }

            "openBatterySettings", "openAppSettings" -> {
                openAppDetailsSettings()
                result.success(true)
            }

            "sendCheckinNow" -> {
                BackgroundMonitorStore.sendCheckinAsync(
                    applicationContext,
                    "android-manual-checkin"
                ) { ok, msg ->
                    Handler(Looper.getMainLooper()).post {
                        result.success(hashMapOf("ok" to ok, "message" to msg))
                    }
                }
            }

            "saveConfig" -> {
                val json = call.argument<String>("json")
                if (json != null) {
                    BackgroundMonitorStore.prefs(applicationContext)
                        .edit()
                        .putString(BackgroundMonitorStore.KEY_SAVED_APP_CONFIG, json)
                        .apply()
                    result.success(true)
                } else {
                    result.success(false)
                }
            }

            "loadConfig" -> {
                val saved = BackgroundMonitorStore.prefs(applicationContext)
                    .getString(BackgroundMonitorStore.KEY_SAVED_APP_CONFIG, null)
                result.success(saved)
            }

            else -> result.notImplemented()
        }
    }

    private fun openAppDetailsSettings() {
        try {
            val intent = Intent(
                Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                Uri.fromParts("package", packageName, null)
            )
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startActivity(intent)
        } catch (_: Throwable) {
            try {
                startActivity(Intent(Settings.ACTION_SETTINGS))
            } catch (_: Throwable) {
            }
        }
    }

    private fun isBatteryUnrestricted(): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) return true
        val pm = getSystemService(Context.POWER_SERVICE) as? PowerManager ?: return false
        return try {
            pm.isIgnoringBatteryOptimizations(packageName)
        } catch (_: Throwable) {
            false
        }
    }

    private fun hasNotificationPermission(): Boolean {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            return checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) ==
                PackageManager.PERMISSION_GRANTED
        }
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager ?: return true
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            nm.areNotificationsEnabled()
        } else {
            true
        }
    }

    private fun buildBackgroundStatusMap(): HashMap<String, Any?> {
        val prefs = BackgroundMonitorStore.prefs(applicationContext)
        val enabled = prefs.getBoolean(BackgroundMonitorStore.KEY_ENABLED, false)
        val includeLoc = prefs.getBoolean(BackgroundMonitorStore.KEY_INCLUDE_LOCATION, false)
        val locGranted = hasLocationPermission()
        val unrestricted = isBatteryUnrestricted()
        val notifGranted = hasNotificationPermission()
        val (battPct, charging) = BackgroundMonitorStore.readBatteryInfo(applicationContext)

        val summary = when {
            !enabled -> "Paused — enable Monitor this device to arm 15-min background check-ins."
            unrestricted -> "Active: 15-min Android JobScheduler + auto-start on reboot (Unrestricted battery)"
            else -> "Active: 15-min JobScheduler (set Battery to Unrestricted so Android doesn't delay check-ins)"
        }

        val map = HashMap<String, Any?>()
        map["platform"] = "android"
        map["monitoring_enabled"] = enabled
        map["include_location"] = includeLoc
        map["location_permission"] = if (locGranted) "granted" else "denied"
        map["background_refresh"] = if (unrestricted) "available" else "optimized"
        map["battery_unrestricted"] = unrestricted
        map["notifications_granted"] = notifGranted
        map["charging"] = charging
        if (battPct != null) {
            map["battery_pct"] = battPct
        }
        prefs.getString(BackgroundMonitorStore.KEY_LAST_CHECKIN_AT, null)?.let {
            map["last_checkin_at"] = it
        }
        prefs.getString(BackgroundMonitorStore.KEY_LAST_CHECKIN_STATUS, null)?.let {
            map["last_checkin_status"] = it
        }
        map["engine_summary"] = summary
        return map
    }

    private fun hasLocationPermission(): Boolean {
        return BackgroundMonitorStore.hasLocationPermission(applicationContext)
    }

    private fun handleLocationRequest(requestPermission: Boolean, result: MethodChannel.Result) {
        if (!hasLocationPermission()) {
            if (!requestPermission || Build.VERSION.SDK_INT < Build.VERSION_CODES.M) {
                result.success(null)
                return
            }
            pendingLocationResult?.success(null)
            pendingLocationResult = result
            requestPermissions(
                arrayOf(
                    Manifest.permission.ACCESS_FINE_LOCATION,
                    Manifest.permission.ACCESS_COARSE_LOCATION
                ),
                LOCATION_PERMISSION_REQUEST_CODE
            )
            return
        }
        resolveDeviceLocation(result)
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        when (requestCode) {
            LOCATION_PERMISSION_REQUEST_CODE -> {
                val pending = pendingLocationResult
                pendingLocationResult = null
                if (pending != null) {
                    if (hasLocationPermission()) {
                        resolveDeviceLocation(pending)
                    } else {
                        pending.success(null)
                    }
                }
            }
            BG_LOCATION_PERMISSION_REQUEST_CODE -> {
                val pending = pendingBgLocationResult
                pendingBgLocationResult = null
                pending?.success(buildBackgroundStatusMap())
            }
            NOTIFICATION_PERMISSION_REQUEST_CODE -> {
                val pending = pendingNotifResult
                pendingNotifResult = null
                pending?.success(hasNotificationPermission())
            }
        }
    }

    @SuppressLint("MissingPermission")
    private fun resolveDeviceLocation(result: MethodChannel.Result) {
        val lm = getSystemService(Context.LOCATION_SERVICE) as? LocationManager
        if (lm == null) {
            result.success(null)
            return
        }

        val bestLast = BackgroundMonitorStore.bestLastKnownLocation(applicationContext)
        val nowMs = System.currentTimeMillis()
        if (bestLast != null && (nowMs - bestLast.time) < 90_000L) {
            result.success(locationToMap(bestLast))
            return
        }

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val provider = when {
                isProviderEnabledSafe(lm, LocationManager.GPS_PROVIDER) -> LocationManager.GPS_PROVIDER
                isProviderEnabledSafe(lm, LocationManager.NETWORK_PROVIDER) -> LocationManager.NETWORK_PROVIDER
                else -> null
            }
            if (provider != null) {
                val replied = AtomicBoolean(false)
                val signal = CancellationSignal()
                val handler = Handler(Looper.getMainLooper())
                val timeout = Runnable {
                    if (replied.compareAndSet(false, true)) {
                        signal.cancel()
                        result.success(bestLast?.let { locationToMap(it) })
                    }
                }
                handler.postDelayed(timeout, 4_500L)
                try {
                    lm.getCurrentLocation(provider, signal, mainExecutor) { loc ->
                        handler.removeCallbacks(timeout)
                        if (replied.compareAndSet(false, true)) {
                            val chosen = loc ?: bestLast
                            result.success(chosen?.let { locationToMap(it) })
                        }
                    }
                    return
                } catch (_: Throwable) {
                    handler.removeCallbacks(timeout)
                    if (!replied.compareAndSet(false, true)) {
                        return
                    }
                }
            }
        }

        result.success(bestLast?.let { locationToMap(it) })
    }

    private fun isProviderEnabledSafe(lm: LocationManager, provider: String): Boolean {
        return try {
            lm.isProviderEnabled(provider)
        } catch (_: Throwable) {
            false
        }
    }

    private fun locationToMap(loc: Location): HashMap<String, Any> {
        val map = HashMap<String, Any>()
        map["lat"] = loc.latitude
        map["lon"] = loc.longitude
        if (loc.hasAccuracy()) {
            map["accuracy_m"] = loc.accuracy.toDouble()
        }
        if (loc.hasAltitude()) {
            map["altitude_m"] = loc.altitude
        }
        if (loc.hasSpeed()) {
            map["speed_mps"] = loc.speed.toDouble()
        }
        map["source"] = "android-${loc.provider ?: "gps"}"
        return map
    }
}

package com.fortytwooclock.meerkat_app

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.RestrictionsManager
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationManager
import android.os.Build
import android.os.CancellationSignal
import android.os.Handler
import android.os.Looper
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.util.concurrent.atomic.AtomicBoolean

class MainActivity : FlutterActivity() {
    companion object {
        private const val MANAGED_CONFIG_CHANNEL = "com.fortytwooclock.meerkat/managed_config"
        private const val LOCATION_CHANNEL = "com.fortytwooclock.meerkat/location"
        private const val LOCATION_PERMISSION_REQUEST_CODE = 4242
    }

    private var pendingLocationResult: MethodChannel.Result? = null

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
    }

    private fun hasLocationPermission(): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) return true
        val fine = checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) ==
            PackageManager.PERMISSION_GRANTED
        val coarse = checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) ==
            PackageManager.PERMISSION_GRANTED
        return fine || coarse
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
        if (requestCode == LOCATION_PERMISSION_REQUEST_CODE) {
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
    }

    @SuppressLint("MissingPermission")
    private fun resolveDeviceLocation(result: MethodChannel.Result) {
        val lm = getSystemService(Context.LOCATION_SERVICE) as? LocationManager
        if (lm == null) {
            result.success(null)
            return
        }

        val bestLast = bestLastKnownLocation(lm)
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

    @SuppressLint("MissingPermission")
    private fun bestLastKnownLocation(lm: LocationManager): Location? {
        val providers = listOf(
            LocationManager.GPS_PROVIDER,
            LocationManager.NETWORK_PROVIDER,
            LocationManager.PASSIVE_PROVIDER
        )
        var best: Location? = null
        for (p in providers) {
            val loc = try {
                lm.getLastKnownLocation(p)
            } catch (_: Throwable) {
                null
            } ?: continue
            if (best == null) {
                best = loc
                continue
            }
            val newer = loc.time > best.time + 60_000L
            val older = best.time > loc.time + 60_000L
            if (newer || (!older && loc.accuracy < best.accuracy)) {
                best = loc
            }
        }
        return best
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

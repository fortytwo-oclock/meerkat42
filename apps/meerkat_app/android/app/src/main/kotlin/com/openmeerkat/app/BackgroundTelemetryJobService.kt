package com.openmeerkat.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.location.Location
import android.location.LocationManager
import android.os.BatteryManager
import android.os.Build
import org.json.JSONObject
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import java.util.concurrent.Executors

object BackgroundMonitorStore {
    private const val PREFS_NAME = "openmeerkat_bg_monitor"
    const val KEY_SAVED_APP_CONFIG = "saved_app_config_json"
    const val KEY_ENABLED = "bg_enabled"
    const val KEY_INCLUDE_LOCATION = "bg_include_location"
    const val KEY_HUB_BASE_URL = "bg_hub_base_url"
    const val KEY_AUTH_TOKEN = "bg_auth_token"
    const val KEY_NODE_ID = "bg_node_id"
    const val KEY_CLIENT_GROUP = "bg_client_group"
    const val KEY_HOSTNAME = "bg_hostname"
    const val KEY_LAST_CHECKIN_AT = "bg_last_checkin_at"
    const val KEY_LAST_CHECKIN_STATUS = "bg_last_checkin_status"

    private const val JOB_ID = 42042
    private const val PERIODIC_INTERVAL_MS = 15L * 60L * 1000L

    private val executor = Executors.newSingleThreadExecutor()

    fun prefs(context: Context): SharedPreferences {
        return context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    }

    fun isEnabled(context: Context): Boolean = prefs(context).getBoolean(KEY_ENABLED, false)

    fun isIncludeLocation(context: Context): Boolean =
        prefs(context).getBoolean(KEY_INCLUDE_LOCATION, false)

    fun scheduleJob(context: Context) {
        val scheduler = context.applicationContext.getSystemService(Context.JOB_SCHEDULER_SERVICE)
            as? JobScheduler ?: return
        val component = ComponentName(context.applicationContext, BackgroundTelemetryJobService::class.java)
        val builder = JobInfo.Builder(JOB_ID, component)
            .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
            .setPersisted(true)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            builder.setPeriodic(PERIODIC_INTERVAL_MS, 5L * 60L * 1000L)
        } else {
            builder.setPeriodic(PERIODIC_INTERVAL_MS)
        }
        try {
            scheduler.schedule(builder.build())
        } catch (_: Throwable) {
            // Ignore scheduling errors on restricted OEM profiles
        }
    }

    fun cancelJob(context: Context) {
        val scheduler = context.applicationContext.getSystemService(Context.JOB_SCHEDULER_SERVICE)
            as? JobScheduler ?: return
        try {
            scheduler.cancel(JOB_ID)
        } catch (_: Throwable) {
        }
    }

    fun readBatteryInfo(context: Context): Pair<Double?, Boolean> {
        val intent = try {
            context.applicationContext.registerReceiver(
                null,
                IntentFilter(Intent.ACTION_BATTERY_CHANGED)
            )
        } catch (_: Throwable) {
            null
        } ?: return Pair(null, false)

        val level = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
        val scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, -1)
        val status = intent.getIntExtra(BatteryManager.EXTRA_STATUS, -1)
        val charging = status == BatteryManager.BATTERY_STATUS_CHARGING ||
            status == BatteryManager.BATTERY_STATUS_FULL
        val pct = if (level >= 0 && scale > 0) {
            Math.round((level * 100.0) / scale.toDouble()).toDouble()
        } else {
            null
        }
        return Pair(pct, charging)
    }

    fun hasLocationPermission(context: Context): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) return true
        val fine = context.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) ==
            PackageManager.PERMISSION_GRANTED
        val coarse = context.checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) ==
            PackageManager.PERMISSION_GRANTED
        return fine || coarse
    }

    @SuppressLint("MissingPermission")
    fun bestLastKnownLocation(context: Context): Location? {
        if (!hasLocationPermission(context)) return null
        val lm = context.applicationContext.getSystemService(Context.LOCATION_SERVICE)
            as? LocationManager ?: return null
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

    @SuppressLint("MissingPermission")
    fun freshLocationOrCached(context: Context): Location? {
        if (!hasLocationPermission(context)) return null
        val lm = context.applicationContext.getSystemService(Context.LOCATION_SERVICE)
            as? LocationManager ?: return null
        val cached = bestLastKnownLocation(context)
        // If we already have a very fresh fix (< 2 minutes old), use it immediately to save battery.
        if (cached != null && (System.currentTimeMillis() - cached.time) < 120_000L) {
            return cached
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val providers = mutableListOf<String>()
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                providers.add(LocationManager.FUSED_PROVIDER)
            }
            providers.add(LocationManager.NETWORK_PROVIDER)
            providers.add(LocationManager.GPS_PROVIDER)
            for (provider in providers) {
                val enabled = try {
                    lm.isProviderEnabled(provider)
                } catch (_: Throwable) {
                    false
                }
                if (!enabled) continue
                val latch = java.util.concurrent.CountDownLatch(1)
                var fresh: Location? = null
                val cancel = android.os.CancellationSignal()
                try {
                    lm.getCurrentLocation(
                        provider,
                        cancel,
                        context.applicationContext.mainExecutor
                    ) { loc ->
                        fresh = loc
                        latch.countDown()
                    }
                    if (!latch.await(8, java.util.concurrent.TimeUnit.SECONDS)) {
                        cancel.cancel()
                    }
                } catch (_: Throwable) {
                    cancel.cancel()
                }
                if (fresh != null) {
                    return fresh
                }
            }
        }
        return cached
    }

    fun sendCheckinAsync(
        context: Context,
        source: String,
        onComplete: ((Boolean, String) -> Unit)? = null
    ) {
        val appCtx = context.applicationContext
        executor.execute {
            val (ok, msg) = sendCheckinBlocking(appCtx, source)
            onComplete?.invoke(ok, msg)
        }
    }

    fun sendCheckinBlocking(context: Context, source: String): Pair<Boolean, String> {
        val p = prefs(context)
        val hubBase = (p.getString(KEY_HUB_BASE_URL, "") ?: "").trim().trimEnd('/')
        val token = (p.getString(KEY_AUTH_TOKEN, "") ?: "").trim()
        val nodeId = (p.getString(KEY_NODE_ID, "") ?: "").trim()
        val group = (p.getString(KEY_CLIENT_GROUP, "default") ?: "default").trim()
        val hostname = (p.getString(KEY_HOSTNAME, Build.MODEL ?: nodeId) ?: nodeId).trim()

        if (hubBase.isEmpty() || token.isEmpty() || nodeId.isEmpty()) {
            return Pair(false, "Missing Hub URL, node ID, or enrollment token")
        }

        val (battPct, charging) = readBatteryInfo(context)
        val payload = JSONObject().apply {
            put("node_id", nodeId)
            put("hostname", if (hostname.isNotEmpty()) hostname else nodeId)
            put("platform", "android")
            put("device_class", "mobile")
            put("arch", Build.SUPPORTED_ABIS.firstOrNull() ?: "arm64")
            put("client_group", if (group.isNotEmpty()) group else "default")
            put("agent_version", "2.0.0-android-bg")
            put("background_source", source)
            put("charging", charging)
            if (battPct != null) {
                put("battery_pct", battPct)
            }
            if (p.getBoolean(KEY_INCLUDE_LOCATION, false)) {
                val loc = freshLocationOrCached(context)
                if (loc != null) {
                    val locJson = JSONObject().apply {
                        put("lat", loc.latitude)
                        put("lon", loc.longitude)
                        put("source", source)
                        if (loc.hasAccuracy()) put("accuracy_m", loc.accuracy.toDouble())
                        if (loc.hasAltitude()) put("altitude_m", loc.altitude)
                        if (loc.hasSpeed()) put("speed_mps", loc.speed.toDouble())
                    }
                    put("location", locJson)
                }
            }
        }

        val isoFmt = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", Locale.US).apply {
            timeZone = TimeZone.getTimeZone("UTC")
        }
        val nowIso = isoFmt.format(Date())

        var conn: HttpURLConnection? = null
        return try {
            val url = URL("$hubBase/api/v1/agent/checkin")
            conn = (url.openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = 12_000
                readTimeout = 15_000
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
                setRequestProperty("Authorization", "Bearer $token")
            }
            OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { writer ->
                writer.write(payload.toString())
            }
            val code = conn.responseCode
            val ok = code in 200..299
            val msg = "HTTP $code ($source)"
            p.edit()
                .putString(KEY_LAST_CHECKIN_AT, nowIso)
                .putString(KEY_LAST_CHECKIN_STATUS, msg)
                .apply()
            Pair(ok, msg)
        } catch (t: Throwable) {
            val msg = t.message ?: t.javaClass.simpleName
            p.edit()
                .putString(KEY_LAST_CHECKIN_AT, nowIso)
                .putString(KEY_LAST_CHECKIN_STATUS, msg)
                .apply()
            Pair(false, msg)
        } finally {
            conn?.disconnect()
        }
    }
}

class BackgroundTelemetryJobService : JobService() {
    override fun onStartJob(params: JobParameters?): Boolean {
        if (!BackgroundMonitorStore.isEnabled(applicationContext)) {
            return false
        }
        BackgroundMonitorStore.sendCheckinAsync(
            applicationContext,
            "android-jobscheduler"
        ) { ok, _ ->
            jobFinished(params, !ok)
        }
        return true
    }

    override fun onStopJob(params: JobParameters?): Boolean {
        return true
    }
}

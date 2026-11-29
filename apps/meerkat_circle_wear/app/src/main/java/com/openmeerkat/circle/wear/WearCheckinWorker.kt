package com.openmeerkat.circle.wear

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.google.android.gms.location.LocationServices
import com.google.android.gms.location.Priority
import kotlinx.coroutines.suspendCancellableCoroutine
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume

/**
 * Standalone LTE / Wi-Fi background check-in worker for Wear OS watches.
 * Runs every 15 minutes even when the wearer leaves their phone at home.
 */
class WearCheckinWorker(
    appContext: Context,
    params: WorkerParameters,
) : CoroutineWorker(appContext, params) {

    @SuppressLint("MissingPermission")
    override suspend fun doWork(): Result {
        val cfg = WatchConfig.load(applicationContext)
        if (!cfg.isPaired || !cfg.sharingEnabled) return Result.success()

        val (batteryPct, charging) = readBattery(applicationContext)
        val loc = fetchCurrentLocation(applicationContext)

        return try {
            WatchApiClient.sendCheckin(
                cfg = cfg,
                lat = loc?.latitude,
                lon = loc?.longitude,
                accuracyM = loc?.accuracy,
                speedMps = if (loc != null && loc.hasSpeed()) loc.speed else null,
                batteryPct = batteryPct,
                charging = charging,
                kind = "checkin",
            )
            Result.success()
        } catch (_: Exception) {
            Result.retry()
        }
    }

    companion object {
        private const val WORK_NAME = "meerkat_circle_wear_bg_checkin"

        fun schedule(context: Context) {
            val req = PeriodicWorkRequestBuilder<WearCheckinWorker>(15, TimeUnit.MINUTES)
                .setConstraints(
                    Constraints.Builder()
                        .setRequiredNetworkType(NetworkType.CONNECTED)
                        .build()
                )
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                WORK_NAME,
                ExistingPeriodicWorkPolicy.UPDATE,
                req,
            )
        }

        fun cancel(context: Context) {
            WorkManager.getInstance(context).cancelUniqueWork(WORK_NAME)
        }

        fun readBattery(context: Context): Pair<Int?, Boolean> {
            val intent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
            val level = intent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
            val scale = intent?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
            val status = intent?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
            val pct = if (level >= 0 && scale > 0) (level * 100 / scale) else null
            val charging = status == BatteryManager.BATTERY_STATUS_CHARGING ||
                status == BatteryManager.BATTERY_STATUS_FULL
            return pct to charging
        }

        @SuppressLint("MissingPermission")
        suspend fun fetchCurrentLocation(context: Context) =
            suspendCancellableCoroutine<android.location.Location?> { cont ->
                val fused = LocationServices.getFusedLocationProviderClient(context)
                fused.getCurrentLocation(Priority.PRIORITY_BALANCED_POWER_ACCURACY, null)
                    .addOnSuccessListener { loc ->
                        if (cont.isActive) cont.resume(loc)
                    }
                    .addOnFailureListener {
                        if (cont.isActive) cont.resume(null)
                    }
            }
    }
}

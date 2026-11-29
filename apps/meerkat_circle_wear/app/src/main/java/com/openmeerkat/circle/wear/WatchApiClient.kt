package com.openmeerkat.circle.wear

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

data class WatchConfig(
    val hubUrl: String = DEFAULT_HUB_URL,
    val checkinToken: String = "",
    val watchId: String = "",
    val label: String = "",
    val circleName: String = "",
    val memberName: String = "",
    val sharingEnabled: Boolean = true,
) {
    val isPaired: Boolean get() = checkinToken.isNotBlank()

    companion object {
        const val DEFAULT_HUB_URL = "https://app.openmeerkat.com"
        private const val PREFS = "meerkat_circle_wear"

        fun load(ctx: Context): WatchConfig {
            val sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            return WatchConfig(
                hubUrl = sp.getString("hub_url", DEFAULT_HUB_URL) ?: DEFAULT_HUB_URL,
                checkinToken = sp.getString("checkin_token", "") ?: "",
                watchId = sp.getString("watch_id", "") ?: "",
                label = sp.getString("label", "") ?: "",
                circleName = sp.getString("circle_name", "") ?: "",
                memberName = sp.getString("member_name", "") ?: "",
                sharingEnabled = sp.getBoolean("sharing_enabled", true),
            )
        }

        fun save(ctx: Context, cfg: WatchConfig) {
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putString("hub_url", cfg.hubUrl)
                .putString("checkin_token", cfg.checkinToken)
                .putString("watch_id", cfg.watchId)
                .putString("label", cfg.label)
                .putString("circle_name", cfg.circleName)
                .putString("member_name", cfg.memberName)
                .putBoolean("sharing_enabled", cfg.sharingEnabled)
                .apply()
        }

        fun clear(ctx: Context) {
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().clear().apply()
        }
    }
}

data class FamilyMemberSnapshot(
    val id: String,
    val displayName: String,
    val initials: String,
    val sharingEnabled: Boolean,
    val batteryPct: Int?,
    val zone: String?,
    val lat: Double?,
    val lon: Double?,
    val lastSeen: String?,
)

data class WatchCircleSnapshot(
    val circleName: String,
    val memberName: String,
    val sharingEnabled: Boolean,
    val wellnessOkToday: Boolean,
    val members: List<FamilyMemberSnapshot>,
)

object WatchApiClient {
    suspend fun pairWithCode(
        hubUrl: String,
        code: String,
        label: String? = null,
    ): WatchConfig = withContext(Dispatchers.IO) {
        val body = JSONObject().apply {
            put("code", code.trim().uppercase())
            put("platform", "wearos")
            if (!label.isNullOrBlank()) put("label", label.trim())
        }
        val resp = request("POST", "$hubUrl/api/v1/circles/watches/pair", token = null, body = body)
        WatchConfig(
            hubUrl = hubUrl,
            checkinToken = resp.getString("checkin_token"),
            watchId = resp.getString("watch_id"),
            label = resp.optString("label", "Wear OS Watch"),
            circleName = resp.optString("circle_name", "My Circle"),
            memberName = resp.optString("member_name", "Me"),
            sharingEnabled = true,
        )
    }

    suspend fun sendCheckin(
        cfg: WatchConfig,
        lat: Double? = null,
        lon: Double? = null,
        accuracyM: Float? = null,
        speedMps: Float? = null,
        batteryPct: Int? = null,
        charging: Boolean? = null,
        heartRateBpm: Int? = null,
        kind: String = "checkin",
        note: String? = null,
    ): String = withContext(Dispatchers.IO) {
        val body = JSONObject().apply {
            if (lat != null && lon != null) {
                put("lat", lat)
                put("lon", lon)
            }
            if (accuracyM != null) put("accuracy_m", accuracyM.toDouble())
            if (speedMps != null) put("speed_mps", speedMps.toDouble())
            if (batteryPct != null) put("battery_pct", batteryPct)
            if (charging != null) put("charging", charging)
            if (heartRateBpm != null) put("heart_rate_bpm", heartRateBpm)
            put("kind", kind)
            if (!note.isNullOrBlank()) put("note", note)
        }
        val resp = request("POST", "${cfg.hubUrl}/api/v1/circles/watches/checkin", cfg.checkinToken, body)
        val zone = resp.optString("zone", "")
        if (kind == "sos") "SOS alert sent!"
        else if (kind == "fall_alert") "Fall alert sent!"
        else if (zone.isNotBlank()) "Updated at $zone"
        else "Location shared ✓"
    }

    suspend fun fetchFamilySnapshot(cfg: WatchConfig): WatchCircleSnapshot =
        withContext(Dispatchers.IO) {
            val resp = request("GET", "${cfg.hubUrl}/api/v1/circles/watches/me", cfg.checkinToken, null)
            val circle = resp.getJSONObject("circle")
            val me = resp.getJSONObject("me")
            val arr = resp.getJSONArray("members")
            val list = buildList {
                for (i in 0 until arr.length()) {
                    val m = arr.getJSONObject(i)
                    val loc = m.optJSONObject("location")
                    add(
                        FamilyMemberSnapshot(
                            id = m.getString("id"),
                            displayName = m.optString("display_name", "Member"),
                            initials = m.optString("initials", "MC"),
                            sharingEnabled = m.optBoolean("sharing_enabled", true),
                            batteryPct = if (m.isNull("battery_pct")) null else m.optDouble("battery_pct").toInt(),
                            zone = loc?.optString("zone")?.takeIf { it.isNotBlank() },
                            lat = loc?.optDouble("lat")?.takeUnless { it.isNaN() },
                            lon = loc?.optDouble("lon")?.takeUnless { it.isNaN() },
                            lastSeen = m.optString("last_seen").takeIf { it.isNotBlank() },
                        )
                    )
                }
            }
            WatchCircleSnapshot(
                circleName = circle.optString("name", cfg.circleName),
                memberName = me.optString("display_name", cfg.memberName),
                sharingEnabled = me.optBoolean("sharing_enabled", true),
                wellnessOkToday = me.optBoolean("wellness_checked_in_today", false),
                members = list,
            )
        }

    private fun request(
        method: String,
        urlStr: String,
        token: String?,
        body: JSONObject?,
    ): JSONObject {
        val conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 10_000
            readTimeout = 12_000
            setRequestProperty("Accept", "application/json")
            setRequestProperty("Content-Type", "application/json")
            if (!token.isNullOrBlank()) {
                setRequestProperty("Authorization", "Bearer $token")
            }
            if (body != null) {
                doOutput = true
                outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
        }
        val code = conn.responseCode
        val stream = if (code in 200..299) conn.inputStream else conn.errorStream
        val raw = stream?.bufferedReader()?.use { it.readText() } ?: "{}"
        conn.disconnect()
        val parsed = JSONObject(raw.ifBlank { "{}" })
        if (code !in 200..299) {
            throw IllegalStateException(parsed.optString("detail", "HTTP $code"))
        }
        return parsed
    }
}

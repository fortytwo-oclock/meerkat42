package com.openmeerkat.circle.wear

import android.Manifest
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.items
import androidx.wear.compose.material.Button
import androidx.wear.compose.material.ButtonDefaults
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Scaffold
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    private val permLauncher = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { /* permissions handled gracefully */ }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        permLauncher.launch(
            arrayOf(
                Manifest.permission.ACCESS_FINE_LOCATION,
                Manifest.permission.ACCESS_COARSE_LOCATION,
            )
        )
        setContent {
            MaterialTheme {
                WearCircleApp(context = this)
            }
        }
    }
}

private val Emerald = Color(0xFF10B981)
private val DarkBg = Color(0xFF070B14)
private val CardBg = Color(0xFF111827)

@Composable
fun WearCircleApp(context: ComponentActivity) {
    var config by remember { mutableStateOf(WatchConfig.load(context)) }
    var snapshot by remember { mutableStateOf<WatchCircleSnapshot?>(null) }
    var statusText by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var confirmSos by remember { mutableStateOf(false) }
    var showFamily by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()

    LaunchedEffect(config.isPaired) {
        if (config.isPaired) {
            WearCheckinWorker.schedule(context)
            runCatching { WatchApiClient.fetchFamilySnapshot(config) }
                .onSuccess { snapshot = it }
        }
    }

    Scaffold(
        timeText = { TimeText() },
        modifier = Modifier
            .fillMaxSize()
            .background(DarkBg),
    ) {
        if (!config.isPaired) {
            WatchPairScreen(
                busy = busy,
                statusText = statusText,
                onPair = { code ->
                    scope.launch {
                        busy = true
                        statusText = "Pairing…"
                        runCatching { WatchApiClient.pairWithCode(WatchConfig.DEFAULT_HUB_URL, code) }
                            .onSuccess { next ->
                                WatchConfig.save(context, next)
                                config = next
                                WearCheckinWorker.schedule(context)
                                statusText = "Paired to ${next.circleName}!"
                            }
                            .onFailure { err -> statusText = err.message ?: "Pairing failed" }
                        busy = false
                    }
                },
            )
        } else if (confirmSos) {
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(16.dp),
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(
                    "Send Emergency SOS?",
                    color = Color(0xFFF87171),
                    fontWeight = FontWeight.Bold,
                    fontSize = 15.sp,
                    textAlign = TextAlign.Center,
                )
                Spacer(Modifier.height(6.dp))
                Text(
                    "Alerts everyone in ${config.circleName} with your GPS location.",
                    color = Color(0xFFCBD5E1),
                    fontSize = 11.sp,
                    textAlign = TextAlign.Center,
                )
                Spacer(Modifier.height(10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = { confirmSos = false },
                        colors = ButtonDefaults.secondaryButtonColors(),
                    ) { Text("No") }
                    Button(
                        onClick = {
                            confirmSos = false
                            scope.launch {
                                busy = true
                                val (batt, chg) = WearCheckinWorker.readBattery(context)
                                val loc = WearCheckinWorker.fetchCurrentLocation(context)
                                statusText = runCatching {
                                    WatchApiClient.sendCheckin(
                                        cfg = config,
                                        lat = loc?.latitude,
                                        lon = loc?.longitude,
                                        batteryPct = batt,
                                        charging = chg,
                                        kind = "sos",
                                        note = "Emergency SOS from Wear OS watch!",
                                    )
                                }.getOrElse { it.message ?: "SOS failed" }
                                busy = false
                            }
                        },
                        colors = ButtonDefaults.buttonColors(backgroundColor = Color(0xFFDC2626)),
                    ) { Text("SOS") }
                }
            }
        } else if (showFamily) {
            ScalingLazyColumn(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 8.dp),
            ) {
                item {
                    Text(
                        config.circleName,
                        color = Emerald,
                        fontWeight = FontWeight.Bold,
                        fontSize = 14.sp,
                    )
                }
                items(snapshot?.members ?: emptyList()) { m ->
                    Chip(
                        modifier = Modifier.fillMaxWidth(),
                        onClick = {},
                        colors = ChipDefaults.chipColors(backgroundColor = CardBg),
                        label = { Text(m.displayName, fontSize = 13.sp) },
                        secondaryLabel = {
                            val info = when {
                                !m.sharingEnabled -> "Paused"
                                m.zone != null -> "At ${m.zone}"
                                else -> "Live"
                            }
                            val batt = m.batteryPct?.let { " · $it%" } ?: ""
                            Text("$info$batt", fontSize = 11.sp, color = Color(0xFF94A3B8))
                        },
                    )
                }
                item {
                    Chip(
                        modifier = Modifier.fillMaxWidth(),
                        onClick = { showFamily = false },
                        colors = ChipDefaults.secondaryChipColors(),
                        label = { Text("Back") },
                    )
                }
            }
        } else {
            ScalingLazyColumn(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 10.dp),
            ) {
                item {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(
                            config.circleName,
                            color = Emerald,
                            fontWeight = FontWeight.Bold,
                            fontSize = 14.sp,
                        )
                        if (statusText != null) {
                            Text(
                                statusText!!,
                                color = Color(0xFFFBBF24),
                                fontSize = 11.sp,
                                textAlign = TextAlign.Center,
                            )
                        }
                    }
                }
                item {
                    Chip(
                        modifier = Modifier.fillMaxWidth(),
                        enabled = !busy,
                        colors = ChipDefaults.chipColors(
                            backgroundColor = Emerald,
                            contentColor = Color(0xFF022C22),
                        ),
                        onClick = {
                            scope.launch {
                                busy = true
                                val (batt, chg) = WearCheckinWorker.readBattery(context)
                                val loc = WearCheckinWorker.fetchCurrentLocation(context)
                                statusText = runCatching {
                                    WatchApiClient.sendCheckin(
                                        cfg = config,
                                        lat = loc?.latitude,
                                        lon = loc?.longitude,
                                        accuracyM = loc?.accuracy,
                                        speedMps = if (loc != null && loc.hasSpeed()) loc.speed else null,
                                        batteryPct = batt,
                                        charging = chg,
                                        kind = "wellness_ok",
                                        note = "I'm Here ✓",
                                    )
                                }.getOrElse { it.message ?: "Check-in failed" }
                                busy = false
                            }
                        },
                        label = { Text("I'm Here ✓", fontWeight = FontWeight.Bold) },
                        secondaryLabel = { Text("Share spot & wellness OK", fontSize = 10.sp) },
                    )
                }
                item {
                    Chip(
                        modifier = Modifier.fillMaxWidth(),
                        colors = ChipDefaults.chipColors(backgroundColor = CardBg),
                        onClick = {
                            showFamily = true
                            scope.launch {
                                runCatching { WatchApiClient.fetchFamilySnapshot(config) }
                                    .onSuccess { snapshot = it }
                            }
                        },
                        label = { Text("Where's Family?") },
                        secondaryLabel = {
                            Text("${snapshot?.members?.size ?: 0} people in Circle", fontSize = 10.sp)
                        },
                    )
                }
                item {
                    Chip(
                        modifier = Modifier.fillMaxWidth(),
                        colors = ChipDefaults.chipColors(backgroundColor = Color(0xFF7F1D1D)),
                        onClick = { confirmSos = true },
                        label = { Text("Emergency SOS", fontWeight = FontWeight.Bold) },
                        secondaryLabel = { Text("2-step family alert", fontSize = 10.sp) },
                    )
                }
                item {
                    Chip(
                        modifier = Modifier.fillMaxWidth(),
                        colors = ChipDefaults.secondaryChipColors(),
                        onClick = {
                            val next = config.copy(sharingEnabled = !config.sharingEnabled)
                            WatchConfig.save(context, next)
                            config = next
                            if (next.sharingEnabled) WearCheckinWorker.schedule(context)
                            else WearCheckinWorker.cancel(context)
                            statusText = if (next.sharingEnabled) "Sharing: ON" else "Sharing: PAUSED"
                        },
                        label = {
                            Text(if (config.sharingEnabled) "Sharing: ON" else "Sharing: PAUSED")
                        },
                    )
                }
                item {
                    Chip(
                        modifier = Modifier.fillMaxWidth(),
                        colors = ChipDefaults.secondaryChipColors(),
                        onClick = {
                            WearCheckinWorker.cancel(context)
                            WatchConfig.clear(context)
                            config = WatchConfig()
                            statusText = null
                        },
                        label = { Text("Unpair Watch", fontSize = 12.sp) },
                    )
                }
            }
        }
    }
}

private val CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789".toList()

@Composable
fun WatchPairScreen(
    busy: Boolean,
    statusText: String?,
    onPair: (String) -> Unit,
) {
    var code by remember { mutableStateOf("") }
    var page by remember { mutableStateOf(0) }

    ScalingLazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 8.dp),
    ) {
        item {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text("Pair Watch", color = Emerald, fontWeight = FontWeight.Bold, fontSize = 14.sp)
                Text(
                    if (code.isEmpty()) "Enter 6-letter code" else code.padEnd(6, '·'),
                    color = Color.White,
                    fontSize = 18.sp,
                    fontWeight = FontWeight.ExtraBold,
                )
                if (statusText != null) {
                    Text(statusText, color = Color(0xFFFBBF24), fontSize = 10.sp)
                }
            }
        }
        val slice = CODE_CHARS.chunked(4).drop(page * 4).take(4)
        items(slice) { rowChars ->
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(4.dp, Alignment.CenterHorizontally),
            ) {
                for (ch in rowChars) {
                    Button(
                        onClick = { if (code.length < 6) code += ch },
                        colors = ButtonDefaults.secondaryButtonColors(),
                    ) { Text(ch.toString(), fontSize = 12.sp) }
                }
            }
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Button(
                    onClick = { page = (page + 1) % 2 },
                    colors = ButtonDefaults.secondaryButtonColors(),
                ) { Text(if (page == 0) "More" else "A–N", fontSize = 11.sp) }
                Button(
                    onClick = { if (code.isNotEmpty()) code = code.dropLast(1) },
                    colors = ButtonDefaults.secondaryButtonColors(),
                ) { Text("⌫", fontSize = 12.sp) }
                Button(
                    enabled = !busy && code.length == 6,
                    onClick = { onPair(code) },
                    colors = ButtonDefaults.buttonColors(backgroundColor = Emerald),
                ) { Text("Go", color = Color(0xFF022C22), fontWeight = FontWeight.Bold) }
            }
        }
    }
}

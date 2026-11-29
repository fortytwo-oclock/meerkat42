import SwiftUI

struct ContentView: View {
    @StateObject private var locationMgr = WatchLocationManager()
    @State private var creds: WatchCredentials = WatchHubClient.shared.loadCredentials()
    @State private var snapshot: WatchCircleSnapshot?
    @State private var pairCode: String = ""
    @State private var statusText: String?
    @State private var busy: Bool = false
    @State private var showSosConfirm: Bool = false

    var body: some View {
        if !creds.isPaired {
            pairingView
        } else {
            TabView {
                actionsTab
                familyTab
            }
            .tabViewStyle(.verticalPage)
            .onAppear {
                locationMgr.requestPermission()
                locationMgr.requestSingleFix()
                WatchLocationManager.scheduleNextBackgroundRefresh()
                Task { await refreshFamily() }
            }
        }
    }

    private var pairingView: some View {
        ScrollView {
            VStack(spacing: 10) {
                Image(systemName: "location.circle.fill")
                    .font(.title2)
                    .foregroundStyle(Color.green)
                Text("Meerkat Circle")
                    .font(.headline)
                Text("Enter the 6-letter Watch Code from your family app:")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
                TextField("MK7F4Q", text: $pairCode)
                    .textInputAutocapitalization(.characters)
                    .multilineTextAlignment(.center)
                if let statusText {
                    Text(statusText)
                        .font(.caption2)
                        .foregroundStyle(.yellow)
                        .multilineTextAlignment(.center)
                }
                Button(busy ? "Pairing…" : "Pair Watch") {
                    Task {
                        busy = true
                        statusText = nil
                        do {
                            creds = try await WatchHubClient.shared.pairWithCode(pairCode)
                            pairCode = ""
                            WatchLocationManager.scheduleNextBackgroundRefresh()
                        } catch {
                            statusText = error.localizedDescription
                        }
                        busy = false
                    }
                }
                .tint(.green)
                .disabled(busy || pairCode.trimmingCharacters(in: .whitespacesAndNewlines).count < 6)
            }
            .padding(.horizontal, 6)
        }
    }

    private var actionsTab: some View {
        ScrollView {
            VStack(spacing: 8) {
                Text(creds.circleName)
                    .font(.footnote.bold())
                    .foregroundStyle(.green)

                if let msg = statusText ?? locationMgr.statusMessage {
                    Text(msg)
                        .font(.caption2)
                        .foregroundStyle(.yellow)
                        .multilineTextAlignment(.center)
                }

                Button {
                    Task { await sendWatchEvent(kind: "wellness_ok", note: "I'm Here ✓") }
                } label: {
                    Label("I'm Here ✓", systemImage: "checkmark.circle.fill")
                        .font(.footnote.bold())
                }
                .tint(.green)
                .disabled(busy)

                Button {
                    locationMgr.toggleLiveWalk(creds: creds)
                } label: {
                    Label(
                        locationMgr.liveWalkActive ? "Stop Live Walk" : "Start Live Walk",
                        systemImage: locationMgr.liveWalkActive ? "figure.walk.circle.fill" : "figure.walk"
                    )
                    .font(.caption)
                }
                .tint(locationMgr.liveWalkActive ? .orange : .blue)

                Button(role: .destructive) {
                    showSosConfirm = true
                } label: {
                    Label("Emergency SOS", systemImage: "exclamationmark.triangle.fill")
                        .font(.footnote.bold())
                }

                Button {
                    creds.sharingEnabled.toggle()
                    WatchHubClient.shared.saveCredentials(creds)
                    statusText = creds.sharingEnabled ? "Sharing: ON" : "Sharing: PAUSED"
                } label: {
                    Text(creds.sharingEnabled ? "Sharing: ON" : "Sharing: PAUSED")
                        .font(.caption2)
                }

                Button("Unpair Watch", role: .destructive) {
                    WatchHubClient.shared.clearCredentials()
                    creds = WatchCredentials()
                    snapshot = nil
                    statusText = nil
                }
                .font(.caption2)
            }
            .padding(.horizontal, 4)
        }
        .confirmationDialog(
            "Send Emergency SOS?",
            isPresented: $showSosConfirm,
            titleVisibility: .visible
        ) {
            Button("Yes, Alert Family Now", role: .destructive) {
                Task { await sendWatchEvent(kind: "sos", note: "Emergency SOS from Apple Watch!") }
            }
            Button("Cancel", role: .cancel) {}
        }
    }

    private var familyTab: some View {
        List {
            Section("Family in \(creds.circleName)") {
                if let members = snapshot?.members, !members.isEmpty {
                    ForEach(members) { m in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(m.displayName)
                                .font(.footnote.bold())
                            HStack(spacing: 4) {
                                Text(
                                    !m.sharingEnabled
                                        ? "Paused"
                                        : (m.location?.zone.map { "At \($0)" } ?? "Live")
                                )
                                .font(.caption2)
                                .foregroundStyle(.green)
                                if let b = m.batteryPct {
                                    Text("· \(Int(b.rounded()))%")
                                        .font(.caption2)
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                    }
                } else {
                    Text("Tap Refresh to check family")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
                Button("Refresh Family") {
                    Task { await refreshFamily() }
                }
            }
        }
    }

    private func sendWatchEvent(kind: String, note: String) async {
        busy = true
        locationMgr.requestSingleFix()
        let loc = locationMgr.lastLocation
        let batt = locationMgr.currentBattery()
        do {
            statusText = try await WatchHubClient.shared.sendCheckin(
                creds: creds,
                lat: loc?.coordinate.latitude,
                lon: loc?.coordinate.longitude,
                accuracyM: loc?.horizontalAccuracy,
                speedMps: (loc?.speed ?? -1) >= 0 ? loc?.speed : nil,
                batteryPct: batt.pct,
                charging: batt.charging,
                kind: kind,
                note: note
            )
        } catch {
            statusText = error.localizedDescription
        }
        busy = false
    }

    private func refreshFamily() async {
        if let snap = try? await WatchHubClient.shared.fetchFamilySnapshot(creds: creds) {
            snapshot = snap
        }
    }
}

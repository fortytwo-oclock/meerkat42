import CoreLocation
import Foundation
import WatchKit

@MainActor
final class WatchLocationManager: NSObject, ObservableObject, CLLocationManagerDelegate {
    @Published var lastLocation: CLLocation?
    @Published var liveWalkActive: Bool = false
    @Published var statusMessage: String?

    private let manager = CLLocationManager()
    private var lastSentAt: Date = .distantPast

    override init() {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyHundredMeters
        manager.distanceFilter = 50
        WKInterfaceDevice.current().isBatteryMonitoringEnabled = true
    }

    func requestPermission() {
        manager.requestAlwaysAuthorization()
    }

    func toggleLiveWalk(creds: WatchCredentials) {
        liveWalkActive.toggle()
        if liveWalkActive {
            manager.desiredAccuracy = kCLLocationAccuracyBest
            manager.distanceFilter = 25
            manager.allowsBackgroundLocationUpdates = true
            manager.startUpdatingLocation()
            statusMessage = "Live walk sharing ON"
        } else {
            manager.stopUpdatingLocation()
            manager.allowsBackgroundLocationUpdates = false
            statusMessage = "Live walk stopped"
        }
    }

    func requestSingleFix() {
        manager.requestLocation()
    }

    func currentBattery() -> (pct: Double?, charging: Bool) {
        let dev = WKInterfaceDevice.current()
        let lvl = dev.batteryLevel
        let pct = lvl >= 0 ? Double((lvl * 100).rounded()) : nil
        let charging = dev.batteryState == .charging || dev.batteryState == .full
        return (pct, charging)
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let latest = locations.last else { return }
        Task { @MainActor in
            self.lastLocation = latest
            let creds = WatchHubClient.shared.loadCredentials()
            guard creds.isPaired, creds.sharingEnabled else { return }
            if self.liveWalkActive && Date().timeIntervalSince(self.lastSentAt) >= 30 {
                self.lastSentAt = Date()
                let batt = self.currentBattery()
                _ = try? await WatchHubClient.shared.sendCheckin(
                    creds: creds,
                    lat: latest.coordinate.latitude,
                    lon: latest.coordinate.longitude,
                    accuracyM: latest.horizontalAccuracy,
                    speedMps: latest.speed >= 0 ? latest.speed : nil,
                    batteryPct: batt.pct,
                    charging: batt.charging,
                    kind: "checkin"
                )
            }
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        Task { @MainActor in
            self.statusMessage = "Waiting for GPS…"
        }
    }

    static func scheduleNextBackgroundRefresh() {
        let next = Date().addingTimeInterval(20 * 60)
        WKApplication.shared().scheduleBackgroundRefresh(withPreferredDate: next, userInfo: nil) { _ in }
    }
}

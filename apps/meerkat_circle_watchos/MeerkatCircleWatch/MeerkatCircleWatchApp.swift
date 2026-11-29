import SwiftUI
import WatchKit

@main
struct MeerkatCircleWatchApp: App {
    @WKApplicationDelegateAdaptor(WatchAppDelegate.self) var delegate

    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}

final class WatchAppDelegate: NSObject, WKApplicationDelegate {
    func handle(_ backgroundTasks: Set<WKRefreshBackgroundTask>) {
        for task in backgroundTasks {
            if let refreshTask = task as? WKApplicationRefreshBackgroundTask {
                Task {
                    let creds = WatchHubClient.shared.loadCredentials()
                    if creds.isPaired && creds.sharingEnabled {
                        WKInterfaceDevice.current().isBatteryMonitoringEnabled = true
                        let lvl = WKInterfaceDevice.current().batteryLevel
                        let pct = lvl >= 0 ? Double((lvl * 100).rounded()) : nil
                        let chg = WKInterfaceDevice.current().batteryState == .charging
                        _ = try? await WatchHubClient.shared.sendCheckin(
                            creds: creds,
                            batteryPct: pct,
                            charging: chg,
                            kind: "checkin"
                        )
                    }
                    await MainActor.run {
                        WatchLocationManager.scheduleNextBackgroundRefresh()
                    }
                    refreshTask.setTaskCompletedWithSnapshot(false)
                }
            } else {
                task.setTaskCompletedWithSnapshot(false)
            }
        }
    }
}

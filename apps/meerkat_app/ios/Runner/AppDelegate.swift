import AuthenticationServices
import BackgroundTasks
import CoreLocation
import Flutter
import UIKit
import UserNotifications

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate, CLLocationManagerDelegate {
  private static let bgTaskIdentifier = "com.openmeerkat.app.telemetryRefresh"
  private static let kSavedAppConfig = "com.openmeerkat.app.saved_config_json"
  private static let kBgEnabled = "com.openmeerkat.bg.enabled"
  private static let kBgIncludeLocation = "com.openmeerkat.bg.include_location"
  private static let kBgHubBaseUrl = "com.openmeerkat.bg.hub_base_url"
  private static let kBgAuthToken = "com.openmeerkat.bg.auth_token"
  private static let kBgNodeId = "com.openmeerkat.bg.node_id"
  private static let kBgClientGroup = "com.openmeerkat.bg.client_group"
  private static let kBgHostname = "com.openmeerkat.bg.hostname"
  private static let kBgLastCheckinAt = "com.openmeerkat.bg.last_checkin_at"
  private static let kBgLastCheckinStatus = "com.openmeerkat.bg.last_checkin_status"
  private static let kRequestedAlwaysOnce = "com.openmeerkat.bg.requested_always_once"

  private var locationManager: CLLocationManager?
  private var pendingLocationResult: FlutterResult?
  private var locationTimeoutWorkItem: DispatchWorkItem?
  private var pendingAlwaysEscalation = false
  private var lastBackgroundPostAt: Date = .distantPast
  private var lastPostedLocation: CLLocation?
  private var bgObserversRegistered = false
  private var authSession: ASWebAuthenticationSession?

  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    UIDevice.current.isBatteryMonitoringEnabled = true
    registerBackgroundTasksIfAvailable()
    registerLifecycleObservers()

    if isBgMonitoringEnabled() {
      syncBackgroundMonitoringState()
      if launchOptions?[.location] != nil {
        let mgr = ensureLocationManager()
        performNativeCheckin(
          location: mgr.location,
          source: "ios-location-relaunch",
          completion: nil
        )
      }
    }

    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
  }

  private func registerLifecycleObservers() {
    guard !bgObserversRegistered else { return }
    bgObserversRegistered = true
    NotificationCenter.default.addObserver(
      self,
      selector: #selector(handleDidEnterBackground),
      name: UIApplication.didEnterBackgroundNotification,
      object: nil
    )
    NotificationCenter.default.addObserver(
      self,
      selector: #selector(handleWillEnterForeground),
      name: UIApplication.willEnterForegroundNotification,
      object: nil
    )
  }

  @objc private func handleDidEnterBackground() {
    guard isBgMonitoringEnabled() else { return }
    scheduleAppRefreshIfAvailable()
    syncBackgroundMonitoringState()
    let loc = isBgIncludeLocation() ? locationManager?.location : nil
    performNativeCheckin(location: loc, source: "ios-enter-background", completion: nil)
  }

  @objc private func handleWillEnterForeground() {
    UIDevice.current.isBatteryMonitoringEnabled = true
  }

  private func registerBackgroundTasksIfAvailable() {
    if #available(iOS 13.0, *) {
      BGTaskScheduler.shared.register(
        forTaskWithIdentifier: Self.bgTaskIdentifier,
        using: nil
      ) { [weak self] task in
        guard let refreshTask = task as? BGAppRefreshTask else {
          task.setTaskCompleted(success: false)
          return
        }
        self?.handleAppRefresh(task: refreshTask)
      }
    }
  }

  private func scheduleAppRefreshIfAvailable() {
    guard isBgMonitoringEnabled() else { return }
    if #available(iOS 13.0, *) {
      let request = BGAppRefreshTaskRequest(identifier: Self.bgTaskIdentifier)
      request.earliestBeginDate = Date(timeIntervalSinceNow: 15 * 60)
      try? BGTaskScheduler.shared.submit(request)
    }
  }

  private func cancelScheduledAppRefreshIfAvailable() {
    if #available(iOS 13.0, *) {
      BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: Self.bgTaskIdentifier)
    }
  }

  @available(iOS 13.0, *)
  private func handleAppRefresh(task: BGAppRefreshTask) {
    scheduleAppRefreshIfAvailable()
    guard isBgMonitoringEnabled() else {
      task.setTaskCompleted(success: true)
      return
    }
    var completed = false
    let finish: (Bool) -> Void = { ok in
      DispatchQueue.main.async {
        if !completed {
          completed = true
          task.setTaskCompleted(success: ok)
        }
      }
    }
    task.expirationHandler = {
      finish(false)
    }
    let loc = isBgIncludeLocation() ? ensureLocationManager().location : nil
    performNativeCheckin(location: loc, source: "ios-bg-refresh") { ok, _ in
      finish(ok)
    }
  }

  func didInitializeImplicitFlutterEngine(_ engineBridge: FlutterImplicitEngineBridge) {
    GeneratedPluginRegistrant.register(with: engineBridge.pluginRegistry)

    let messenger = engineBridge.applicationRegistrar.messenger()

    let mdmChannel = FlutterMethodChannel(
      name: "com.fortytwooclock.meerkat/managed_config",
      binaryMessenger: messenger
    )
    mdmChannel.setMethodCallHandler { call, result in
      if call.method == "getManagedConfig" {
        let managed = UserDefaults.standard.dictionary(forKey: "com.apple.configuration.managed")
        result(managed)
      } else {
        result(FlutterMethodNotImplemented)
      }
    }

    let locChannel = FlutterMethodChannel(
      name: "com.fortytwooclock.meerkat/location",
      binaryMessenger: messenger
    )
    locChannel.setMethodCallHandler { [weak self] call, result in
      guard let self = self else {
        result(nil)
        return
      }
      if call.method == "requestAndGetLocation" {
        let args = call.arguments as? [String: Any]
        let requestPermission = (args?["request_permission"] as? Bool) ?? false
        self.handleLocationRequest(requestPermission: requestPermission, result: result)
      } else {
        result(FlutterMethodNotImplemented)
      }
    }

    let bgChannel = FlutterMethodChannel(
      name: "com.fortytwooclock.meerkat/background_monitor",
      binaryMessenger: messenger
    )
    bgChannel.setMethodCallHandler { [weak self] call, result in
      guard let self = self else {
        result(nil)
        return
      }
      self.handleBackgroundChannelCall(call: call, result: result)
    }

    let authBrowserChannel = FlutterMethodChannel(
      name: "com.fortytwooclock.meerkat/auth_browser",
      binaryMessenger: messenger
    )
    authBrowserChannel.setMethodCallHandler { [weak self] call, result in
      guard let self = self else {
        result(nil)
        return
      }
      if call.method == "openAuthSession" {
        let args = call.arguments as? [String: Any]
        guard let urlStr = args?["url"] as? String, !urlStr.isEmpty else {
          result(FlutterError(code: "INVALID_URL", message: "Missing auth URL", details: nil))
          return
        }
        let scheme = (args?["callback_scheme"] as? String) ?? "meerkat42"
        self.openWebAuthSession(urlString: urlStr, callbackScheme: scheme, result: result)
      } else {
        result(FlutterMethodNotImplemented)
      }
    }
  }

  // MARK: - Background Monitor Channel

  private func handleBackgroundChannelCall(call: FlutterMethodCall, result: @escaping FlutterResult) {
    switch call.method {
    case "getStatus":
      buildStatusPayload(completion: result)

    case "configure":
      let args = call.arguments as? [String: Any] ?? [:]
      let defaults = UserDefaults.standard
      if let enabled = args["enabled"] as? Bool {
        defaults.set(enabled, forKey: Self.kBgEnabled)
      }
      if let includeLoc = args["include_location"] as? Bool {
        defaults.set(includeLoc, forKey: Self.kBgIncludeLocation)
      }
      if let hub = args["hub_base_url"] as? String {
        defaults.set(hub, forKey: Self.kBgHubBaseUrl)
      }
      if let token = args["auth_token"] as? String {
        defaults.set(token, forKey: Self.kBgAuthToken)
      }
      if let nodeId = args["node_id"] as? String {
        defaults.set(nodeId, forKey: Self.kBgNodeId)
      }
      if let group = args["client_group"] as? String {
        defaults.set(group, forKey: Self.kBgClientGroup)
      }
      if let host = args["hostname"] as? String {
        defaults.set(host, forKey: Self.kBgHostname)
      }
      syncBackgroundMonitoringState()
      buildStatusPayload(completion: result)

    case "requestLocationPermission":
      requestLocationWhenInUseOrAlways(upgradeToAlways: false, result: result)

    case "requestLocationAlways":
      requestLocationWhenInUseOrAlways(upgradeToAlways: true, result: result)

    case "requestNotifications":
      UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .badge, .sound]) { granted, _ in
        DispatchQueue.main.async {
          result(granted)
        }
      }

    case "openAppSettings", "openBatterySettings":
      openSystemSettings()
      result(true)

    case "sendCheckinNow":
      let loc = isBgIncludeLocation() ? ensureLocationManager().location : nil
      performNativeCheckin(location: loc, source: "ios-manual-checkin") { ok, msg in
        DispatchQueue.main.async {
          result(["ok": ok, "message": msg])
        }
      }

    case "saveConfig":
      if let json = (call.arguments as? [String: Any])?["json"] as? String {
        UserDefaults.standard.set(json, forKey: Self.kSavedAppConfig)
        result(true)
      } else {
        result(false)
      }

    case "loadConfig":
      result(UserDefaults.standard.string(forKey: Self.kSavedAppConfig))

    default:
      result(FlutterMethodNotImplemented)
    }
  }

  private func openSystemSettings() {
    guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
    DispatchQueue.main.async {
      if UIApplication.shared.canOpenURL(url) {
        UIApplication.shared.open(url, options: [:], completionHandler: nil)
      }
    }
  }

  private func requestLocationWhenInUseOrAlways(upgradeToAlways: Bool, result: @escaping FlutterResult) {
    let mgr = ensureLocationManager()
    let status = currentLocationAuthStatus(mgr)
    switch status {
    case .authorizedAlways:
      syncBackgroundMonitoringState()
      buildStatusPayload(completion: result)
    case .notDetermined:
      pendingAlwaysEscalation = upgradeToAlways
      mgr.requestWhenInUseAuthorization()
      DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in
        self?.buildStatusPayload(completion: result)
      }
    case .authorizedWhenInUse:
      if upgradeToAlways {
        let alreadyAsked = UserDefaults.standard.bool(forKey: Self.kRequestedAlwaysOnce)
        if !alreadyAsked {
          UserDefaults.standard.set(true, forKey: Self.kRequestedAlwaysOnce)
          mgr.requestAlwaysAuthorization()
        } else {
          openSystemSettings()
        }
      }
      DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in
        self?.buildStatusPayload(completion: result)
      }
    case .denied, .restricted:
      openSystemSettings()
      buildStatusPayload(completion: result)
    @unknown default:
      buildStatusPayload(completion: result)
    }
  }

  private func syncBackgroundMonitoringState() {
    let enabled = isBgMonitoringEnabled()
    let includeLoc = isBgIncludeLocation()

    if !enabled {
      cancelScheduledAppRefreshIfAvailable()
      if let mgr = locationManager {
        mgr.stopUpdatingLocation()
        mgr.stopMonitoringSignificantLocationChanges()
        mgr.stopMonitoringVisits()
        mgr.allowsBackgroundLocationUpdates = false
      }
      return
    }

    scheduleAppRefreshIfAvailable()

    let mgr = ensureLocationManager()
    let status = currentLocationAuthStatus(mgr)
    let hasLocationPerm = (status == .authorizedAlways || status == .authorizedWhenInUse)
    if includeLoc && hasLocationPerm {
      mgr.desiredAccuracy = kCLLocationAccuracyHundredMeters
      // Use kCLDistanceFilterNone so stationary devices still receive periodic
      // CoreLocation heartbeats (throttled to 5m stationary / 45s moving below).
      mgr.distanceFilter = kCLDistanceFilterNone
      mgr.pausesLocationUpdatesAutomatically = false
      mgr.allowsBackgroundLocationUpdates = true
      if #available(iOS 11.0, *) {
        mgr.showsBackgroundLocationIndicator = true
      }
      mgr.startUpdatingLocation()
      if status == .authorizedAlways {
        mgr.startMonitoringSignificantLocationChanges()
        mgr.startMonitoringVisits()
      }
    } else {
      mgr.stopUpdatingLocation()
      mgr.stopMonitoringSignificantLocationChanges()
      mgr.stopMonitoringVisits()
      mgr.allowsBackgroundLocationUpdates = false
    }
  }

  private func buildStatusPayload(completion: @escaping FlutterResult) {
    UIDevice.current.isBatteryMonitoringEnabled = true
    let mgr = ensureLocationManager()
    let locStatus = currentLocationAuthStatus(mgr)
    let locPerm: String
    switch locStatus {
    case .authorizedAlways: locPerm = "always"
    case .authorizedWhenInUse: locPerm = "when_in_use"
    case .denied: locPerm = "denied"
    case .restricted: locPerm = "restricted"
    case .notDetermined: locPerm = "not_determined"
    @unknown default: locPerm = "not_determined"
    }

    let bgRefresh: String
    switch UIApplication.shared.backgroundRefreshStatus {
    case .available: bgRefresh = "available"
    case .denied: bgRefresh = "denied"
    case .restricted: bgRefresh = "restricted"
    @unknown default: bgRefresh = "denied"
    }

    let rawBatt = UIDevice.current.batteryLevel
    let battPct: Double? = rawBatt >= 0 ? Double((rawBatt * 100.0).rounded()) : nil
    let state = UIDevice.current.batteryState
    let charging = (state == .charging || state == .full)

    let enabled = isBgMonitoringEnabled()
    let includeLoc = isBgIncludeLocation()
    let summary: String
    if !enabled {
      summary = "Paused — enable Monitor this device to arm screen-off check-ins."
    } else if includeLoc && locPerm == "always" {
      summary = "Active: BGAppRefresh + Significant Location (stays live with screen off)"
    } else if bgRefresh == "available" {
      summary = "Active: BGAppRefresh periodic check-in (upgrade Location to Always for continuous GPS)"
    } else {
      summary = "Limited: turn on Background App Refresh in iOS Settings for screen-off check-ins"
    }

    UNUserNotificationCenter.current().getNotificationSettings { settings in
      let notifGranted = settings.authorizationStatus == .authorized
        || settings.authorizationStatus == .provisional
      var payload: [String: Any] = [
        "platform": "ios",
        "monitoring_enabled": enabled,
        "include_location": includeLoc,
        "location_permission": locPerm,
        "background_refresh": bgRefresh,
        "battery_unrestricted": bgRefresh == "available",
        "notifications_granted": notifGranted,
        "charging": charging,
        "engine_summary": summary,
      ]
      if let pct = battPct {
        payload["battery_pct"] = pct
      }
      if let lastAt = UserDefaults.standard.string(forKey: Self.kBgLastCheckinAt) {
        payload["last_checkin_at"] = lastAt
      }
      if let lastSt = UserDefaults.standard.string(forKey: Self.kBgLastCheckinStatus) {
        payload["last_checkin_status"] = lastSt
      }
      DispatchQueue.main.async {
        completion(payload)
      }
    }
  }

  private func performNativeCheckin(
    location: CLLocation?,
    source: String,
    completion: ((Bool, String) -> Void)?
  ) {
    let defaults = UserDefaults.standard
    let hubBase = (defaults.string(forKey: Self.kBgHubBaseUrl) ?? "")
      .trimmingCharacters(in: .whitespacesAndNewlines)
      .trimmingCharacters(in: CharacterSet(charactersIn: "/"))
    let token = (defaults.string(forKey: Self.kBgAuthToken) ?? "")
      .trimmingCharacters(in: .whitespacesAndNewlines)
    let nodeId = (defaults.string(forKey: Self.kBgNodeId) ?? "")
      .trimmingCharacters(in: .whitespacesAndNewlines)
    let group = (defaults.string(forKey: Self.kBgClientGroup) ?? "default")
      .trimmingCharacters(in: .whitespacesAndNewlines)
    let hostname = (defaults.string(forKey: Self.kBgHostname) ?? UIDevice.current.name)
      .trimmingCharacters(in: .whitespacesAndNewlines)

    guard !hubBase.isEmpty, !token.isEmpty, !nodeId.isEmpty,
          let url = URL(string: "\(hubBase)/api/v1/agent/checkin") else {
      completion?(false, "Missing Hub URL, node ID, or enrollment token")
      return
    }

    UIDevice.current.isBatteryMonitoringEnabled = true
    let rawBatt = UIDevice.current.batteryLevel
    let battState = UIDevice.current.batteryState

    var body: [String: Any] = [
      "node_id": nodeId,
      "hostname": hostname.isEmpty ? nodeId : hostname,
      "platform": "ios",
      "device_class": "mobile",
      "arch": "arm64",
      "client_group": group.isEmpty ? "default" : group,
      "agent_version": "2.0.0-ios-bg",
      "background_source": source,
      "charging": (battState == .charging || battState == .full),
    ]
    if rawBatt >= 0 {
      body["battery_pct"] = Double((rawBatt * 100.0).rounded())
    }
    if isBgIncludeLocation(), let loc = location {
      var locObj: [String: Any] = [
        "lat": loc.coordinate.latitude,
        "lon": loc.coordinate.longitude,
        "source": source,
      ]
      if loc.horizontalAccuracy >= 0 {
        locObj["accuracy_m"] = loc.horizontalAccuracy
      }
      if loc.verticalAccuracy >= 0 {
        locObj["altitude_m"] = loc.altitude
      }
      if loc.speed >= 0 {
        locObj["speed_mps"] = loc.speed
      }
      body["location"] = locObj
    }

    guard let jsonData = try? JSONSerialization.data(withJSONObject: body) else {
      completion?(false, "Failed to encode check-in payload")
      return
    }

    var request = URLRequest(url: url, timeoutInterval: 15)
    request.httpMethod = "POST"
    request.setValue("application/json", forHTTPHeaderField: "Content-Type")
    request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
    request.httpBody = jsonData

    var bgTaskId: UIBackgroundTaskIdentifier = .invalid
    bgTaskId = UIApplication.shared.beginBackgroundTask(withName: "OpenMeerkatCheckin") {
      if bgTaskId != .invalid {
        UIApplication.shared.endBackgroundTask(bgTaskId)
        bgTaskId = .invalid
      }
    }

    lastBackgroundPostAt = Date()
    URLSession.shared.dataTask(with: request) { _, response, error in
      let nowIso = ISO8601DateFormatter().string(from: Date())
      let statusCode = (response as? HTTPURLResponse)?.statusCode ?? 0
      let ok = (error == nil && statusCode >= 200 && statusCode < 300)
      let msg = ok
        ? "HTTP \(statusCode) (\(source))"
        : (error?.localizedDescription ?? "HTTP \(statusCode)")
      UserDefaults.standard.set(nowIso, forKey: Self.kBgLastCheckinAt)
      UserDefaults.standard.set(msg, forKey: Self.kBgLastCheckinStatus)
      completion?(ok, msg)
      if bgTaskId != .invalid {
        UIApplication.shared.endBackgroundTask(bgTaskId)
        bgTaskId = .invalid
      }
    }.resume()
  }

  private func isBgMonitoringEnabled() -> Bool {
    return UserDefaults.standard.bool(forKey: Self.kBgEnabled)
  }

  private func isBgIncludeLocation() -> Bool {
    return UserDefaults.standard.bool(forKey: Self.kBgIncludeLocation)
  }

  private func currentLocationAuthStatus(_ mgr: CLLocationManager) -> CLAuthorizationStatus {
    if #available(iOS 14.0, *) {
      return mgr.authorizationStatus
    }
    return CLLocationManager.authorizationStatus()
  }

  // MARK: - CoreLocation

  private func ensureLocationManager() -> CLLocationManager {
    if let existing = locationManager {
      return existing
    }
    let mgr = CLLocationManager()
    mgr.delegate = self
    mgr.desiredAccuracy = kCLLocationAccuracyBest
    mgr.pausesLocationUpdatesAutomatically = false
    locationManager = mgr
    return mgr
  }

  private func handleLocationRequest(requestPermission: Bool, result: @escaping FlutterResult) {
    let mgr = ensureLocationManager()
    let status = currentLocationAuthStatus(mgr)

    switch status {
    case .authorizedAlways, .authorizedWhenInUse:
      fetchFreshOrCachedLocation(mgr: mgr, result: result)
    case .notDetermined:
      if !requestPermission {
        result(nil)
        return
      }
      finishPending(with: nil)
      pendingLocationResult = result
      mgr.requestWhenInUseAuthorization()
    default:
      result(nil)
    }
  }

  private func fetchFreshOrCachedLocation(mgr: CLLocationManager, result: @escaping FlutterResult) {
    if let cached = mgr.location, abs(cached.timestamp.timeIntervalSinceNow) < 90 {
      result(locationToDictionary(cached))
      return
    }
    finishPending(with: nil)
    pendingLocationResult = result

    let fallback = mgr.location
    let work = DispatchWorkItem { [weak self] in
      guard let self = self else { return }
      self.finishPending(with: fallback.map { self.locationToDictionary($0) })
    }
    locationTimeoutWorkItem = work
    DispatchQueue.main.asyncAfter(deadline: .now() + 5.0, execute: work)
    mgr.requestLocation()
  }

  private func finishPending(with payload: [String: Any]?) {
    locationTimeoutWorkItem?.cancel()
    locationTimeoutWorkItem = nil
    if let callback = pendingLocationResult {
      pendingLocationResult = nil
      callback(payload)
    }
  }

  private func locationToDictionary(_ loc: CLLocation) -> [String: Any] {
    var map: [String: Any] = [
      "lat": loc.coordinate.latitude,
      "lon": loc.coordinate.longitude,
      "source": "ios-corelocation",
    ]
    if loc.horizontalAccuracy >= 0 {
      map["accuracy_m"] = loc.horizontalAccuracy
    }
    if loc.verticalAccuracy >= 0 {
      map["altitude_m"] = loc.altitude
    }
    if loc.speed >= 0 {
      map["speed_mps"] = loc.speed
    }
    return map
  }

  func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
    let status = currentLocationAuthStatus(manager)
    if pendingAlwaysEscalation && status == .authorizedWhenInUse {
      pendingAlwaysEscalation = false
      UserDefaults.standard.set(true, forKey: Self.kRequestedAlwaysOnce)
      manager.requestAlwaysAuthorization()
    }
    syncBackgroundMonitoringState()

    guard let pending = pendingLocationResult else { return }
    if status == .authorizedAlways || status == .authorizedWhenInUse {
      pendingLocationResult = nil
      fetchFreshOrCachedLocation(mgr: manager, result: pending)
    } else if status != .notDetermined {
      finishPending(with: nil)
    }
  }

  func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
    guard let loc = locations.last else { return }
    if pendingLocationResult != nil {
      finishPending(with: locationToDictionary(loc))
    }
    if isBgMonitoringEnabled() && isBgIncludeLocation() {
      let inBackground = UIApplication.shared.applicationState != .active
      let elapsed = Date().timeIntervalSince(lastBackgroundPostAt)
      let movedMeters = lastPostedLocation.map { loc.distance(from: $0) } ?? 999.0
      let shouldPost = inBackground && (
        (movedMeters >= 25.0 && elapsed >= 45.0) || elapsed >= 300.0
      )
      if shouldPost {
        lastPostedLocation = loc
        performNativeCheckin(location: loc, source: "ios-corelocation-bg", completion: nil)
      }
    }
  }

  func locationManager(_ manager: CLLocationManager, didVisit visit: CLVisit) {
    guard isBgMonitoringEnabled() && isBgIncludeLocation() else { return }
    let loc = CLLocation(latitude: visit.coordinate.latitude, longitude: visit.coordinate.longitude)
    lastPostedLocation = loc
    performNativeCheckin(location: loc, source: "ios-visit-bg", completion: nil)
  }

  func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
    let fallback = manager.location.map { locationToDictionary($0) }
    finishPending(with: fallback)
  }

  // MARK: - Clerk / Web Auth Session (ASWebAuthenticationSession)

  private func openWebAuthSession(
    urlString: String,
    callbackScheme: String,
    result: @escaping FlutterResult
  ) {
    guard let url = URL(string: urlString) else {
      result(FlutterError(code: "INVALID_URL", message: "Invalid auth URL", details: nil))
      return
    }
    DispatchQueue.main.async { [weak self] in
      guard let self = self else {
        result(nil)
        return
      }
      self.authSession?.cancel()
      let session = ASWebAuthenticationSession(
        url: url,
        callbackURLScheme: callbackScheme
      ) { [weak self] callbackURL, error in
        DispatchQueue.main.async {
          self?.authSession = nil
          if let callbackURL = callbackURL {
            result([
              "completed": true,
              "callback_url": callbackURL.absoluteString,
            ])
          } else if let nsErr = error as NSError?,
                    nsErr.domain == ASWebAuthenticationSessionErrorDomain,
                    nsErr.code == ASWebAuthenticationSessionError.canceledLogin.rawValue {
            result(["cancelled": true])
          } else {
            result(
              FlutterError(
                code: "AUTH_SESSION_FAILED",
                message: error?.localizedDescription ?? "Sign-in did not complete",
                details: nil
              )
            )
          }
        }
      }
      if #available(iOS 13.0, *) {
        session.presentationContextProvider = self
        // Share Safari cookies so Google / Apple / Clerk 1-tap sign-in works seamlessly.
        session.prefersEphemeralWebBrowserSession = false
      }
      self.authSession = session
      if !session.start() {
        self.authSession = nil
        result(
          FlutterError(
            code: "AUTH_START_FAILED",
            message: "Unable to present sign-in sheet",
            details: nil
          )
        )
      }
    }
  }
}

@available(iOS 13.0, *)
extension AppDelegate: ASWebAuthenticationPresentationContextProviding {
  func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor {
    let scenes = UIApplication.shared.connectedScenes
      .compactMap { $0 as? UIWindowScene }
    for scene in scenes {
      if let keyWindow = scene.windows.first(where: { $0.isKeyWindow }) {
        return keyWindow
      }
    }
    if let fallback = scenes.first?.windows.first {
      return fallback
    }
    return ASPresentationAnchor()
  }
}

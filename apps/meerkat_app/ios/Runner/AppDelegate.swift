import CoreLocation
import Flutter
import UIKit

@main
@objc class AppDelegate: FlutterAppDelegate, FlutterImplicitEngineDelegate, CLLocationManagerDelegate {
  private var locationManager: CLLocationManager?
  private var pendingLocationResult: FlutterResult?
  private var locationTimeoutWorkItem: DispatchWorkItem?

  override func application(
    _ application: UIApplication,
    didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?
  ) -> Bool {
    UIDevice.current.isBatteryMonitoringEnabled = true
    return super.application(application, didFinishLaunchingWithOptions: launchOptions)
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
  }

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
    let status: CLAuthorizationStatus
    if #available(iOS 14.0, *) {
      status = mgr.authorizationStatus
    } else {
      status = CLLocationManager.authorizationStatus()
    }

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
    guard let pending = pendingLocationResult else { return }
    let status: CLAuthorizationStatus
    if #available(iOS 14.0, *) {
      status = manager.authorizationStatus
    } else {
      status = CLLocationManager.authorizationStatus()
    }
    if status == .authorizedAlways || status == .authorizedWhenInUse {
      pendingLocationResult = nil
      fetchFreshOrCachedLocation(mgr: manager, result: pending)
    } else if status != .notDetermined {
      finishPending(with: nil)
    }
  }

  func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
    if let loc = locations.last {
      finishPending(with: locationToDictionary(loc))
    }
  }

  func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
    let fallback = manager.location.map { locationToDictionary($0) }
    finishPending(with: fallback)
  }
}

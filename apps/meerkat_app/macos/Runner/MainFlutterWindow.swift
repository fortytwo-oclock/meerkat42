import Cocoa
import CoreLocation
import FlutterMacOS

private final class MacLocationBridge: NSObject, CLLocationManagerDelegate {
  private let manager = CLLocationManager()
  private var pendingLocationResult: FlutterResult?
  private var pendingPermissionResult: FlutterResult?
  private var timeoutWorkItem: DispatchWorkItem?

  override init() {
    super.init()
    manager.delegate = self
    manager.desiredAccuracy = kCLLocationAccuracyHundredMeters
  }

  func currentPermissionStatus() -> String {
    if !CLLocationManager.locationServicesEnabled() {
      return "services_disabled"
    }
    switch manager.authorizationStatus {
    case .authorizedAlways:
      return "authorized"
    case .denied:
      return "denied"
    case .restricted:
      return "restricted"
    case .notDetermined:
      return "not_determined"
    @unknown default:
      return "not_determined"
    }
  }

  func openLocationSettings() -> Bool {
    guard let url = URL(
      string: "x-apple.systempreferences:com.apple.preference.security?Privacy_LocationServices"
    ) else {
      return false
    }
    return NSWorkspace.shared.open(url)
  }

  func handlePermissionRequest(result: @escaping FlutterResult) {
    DispatchQueue.main.async {
      let current = self.currentPermissionStatus()
      if current != "not_determined" {
        result(current)
        return
      }

      self.finishPermission(with: self.currentPermissionStatus())
      self.pendingPermissionResult = result

      let timeout = DispatchWorkItem { [weak self] in
        guard let self = self else { return }
        self.finishPermission(with: self.currentPermissionStatus())
      }
      self.timeoutWorkItem?.cancel()
      self.timeoutWorkItem = timeout
      DispatchQueue.main.asyncAfter(deadline: .now() + 30.0, execute: timeout)

      self.manager.requestWhenInUseAuthorization()
    }
  }

  func handleLocationRequest(requestPermission: Bool, result: @escaping FlutterResult) {
    DispatchQueue.main.async {
      if !CLLocationManager.locationServicesEnabled() {
        result(nil)
        return
      }

      let status = self.manager.authorizationStatus
      if status == .denied || status == .restricted {
        result(nil)
        return
      }

      // Return a fresh cached fix immediately if authorized and recent (< 2 min).
      if let cached = self.manager.location,
         abs(cached.timestamp.timeIntervalSinceNow) < 120,
         status == .authorizedAlways {
        result(self.serialize(cached))
        return
      }

      // Replace any in-flight callback cleanly so Flutter never hangs.
      self.finishLocation(with: nil)
      self.pendingLocationResult = result

      let waitSeconds: TimeInterval = (status == .notDetermined) ? 30.0 : 12.0
      let timeout = DispatchWorkItem { [weak self] in
        guard let self = self else { return }
        if let fallback = self.manager.location {
          self.finishLocation(with: self.serialize(fallback))
        } else {
          self.finishLocation(with: nil)
        }
      }
      self.timeoutWorkItem = timeout
      DispatchQueue.main.asyncAfter(deadline: .now() + waitSeconds, execute: timeout)

      if status == .notDetermined {
        if !requestPermission {
          self.finishLocation(with: nil)
          return
        }
        // Prompt macOS Location Services first; locationManagerDidChangeAuthorization
        // triggers requestLocation() once the user clicks Allow.
        self.manager.requestWhenInUseAuthorization()
      } else {
        self.manager.requestLocation()
      }
    }
  }

  private func serialize(_ loc: CLLocation) -> [String: Any] {
    var payload: [String: Any] = [
      "lat": loc.coordinate.latitude,
      "lon": loc.coordinate.longitude,
      "source": "macos-corelocation",
    ]
    if loc.horizontalAccuracy >= 0 {
      payload["accuracy_m"] = loc.horizontalAccuracy
    }
    return payload
  }

  private func finishLocation(with value: Any?) {
    timeoutWorkItem?.cancel()
    timeoutWorkItem = nil
    let cb = pendingLocationResult
    pendingLocationResult = nil
    cb?(value)
  }

  private func finishPermission(with status: String) {
    if pendingLocationResult == nil {
      timeoutWorkItem?.cancel()
      timeoutWorkItem = nil
    }
    let cb = pendingPermissionResult
    pendingPermissionResult = nil
    cb?(status)
  }

  func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
    let statusStr = currentPermissionStatus()
    if pendingPermissionResult != nil && statusStr != "not_determined" {
      finishPermission(with: statusStr)
    }

    guard pendingLocationResult != nil else { return }
    switch manager.authorizationStatus {
    case .authorizedAlways:
      manager.requestLocation()
    case .denied, .restricted:
      finishLocation(with: nil)
    case .notDetermined:
      break
    @unknown default:
      break
    }
  }

  func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
    guard let latest = locations.last else { return }
    finishLocation(with: serialize(latest))
  }

  func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
    // CoreLocation emits CLError.locationUnknown transiently while acquiring a Wi-Fi fix.
    if let clError = error as? CLError, clError.code == .locationUnknown {
      return
    }
    if let fallback = manager.location {
      finishLocation(with: serialize(fallback))
    } else {
      finishLocation(with: nil)
    }
  }
}

class MainFlutterWindow: NSWindow {
  private let locationBridge = MacLocationBridge()

  override func awakeFromNib() {
    let flutterViewController = FlutterViewController()
    let windowFrame = self.frame
    self.contentViewController = flutterViewController
    self.setFrame(windowFrame, display: true)

    RegisterGeneratedPlugins(registry: flutterViewController)

    let messenger = flutterViewController.engine.binaryMessenger

    let channel = FlutterMethodChannel(
      name: "com.fortytwooclock.meerkat/managed_config",
      binaryMessenger: messenger
    )
    channel.setMethodCallHandler { call, result in
      if call.method == "getManagedConfig" {
        if let managed = UserDefaults.standard.dictionary(forKey: "com.apple.configuration.managed") {
          result(managed)
          return
        }
        // Fallback: support direct MDM preference keys pushed via .mobileconfig
        let defaults = UserDefaults.standard
        var map: [String: Any] = [:]
        for key in ["hub_url", "enroll_token", "client_group", "operator_token"] {
          if let val = defaults.string(forKey: key), !val.isEmpty {
            map[key] = val
          }
        }
        if defaults.object(forKey: "lock_server") != nil {
          map["lock_server"] = defaults.bool(forKey: "lock_server")
        }
        result(map.isEmpty ? nil : map)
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
      switch call.method {
      case "getPermissionStatus":
        result(self.locationBridge.currentPermissionStatus())
      case "requestPermission":
        self.locationBridge.handlePermissionRequest(result: result)
      case "openLocationSettings":
        result(self.locationBridge.openLocationSettings())
      case "requestAndGetLocation":
        let args = call.arguments as? [String: Any]
        let requestPermission = (args?["request_permission"] as? Bool) ?? false
        self.locationBridge.handleLocationRequest(
          requestPermission: requestPermission,
          result: result
        )
      default:
        result(FlutterMethodNotImplemented)
      }
    }

    super.awakeFromNib()
  }
}

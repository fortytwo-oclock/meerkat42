import Foundation

struct WatchCredentials: Codable {
    var hubUrl: String = "https://app.openmeerkat.com"
    var checkinToken: String = ""
    var watchId: String = ""
    var label: String = "Apple Watch"
    var circleName: String = ""
    var memberName: String = ""
    var sharingEnabled: Bool = true

    var isPaired: Bool { !checkinToken.isEmpty }
}

struct WatchMemberLocation: Codable {
    let lat: Double?
    let lon: Double?
    let zone: String?
    let speedMps: Double?
    let updatedAt: String?

    enum CodingKeys: String, CodingKey {
        case lat, lon, zone
        case speedMps = "speed_mps"
        case updatedAt = "updated_at"
    }
}

struct WatchFamilyMember: Codable, Identifiable {
    let id: String
    let displayName: String
    let initials: String
    let sharingEnabled: Bool
    let batteryPct: Double?
    let lastSeen: String?
    let location: WatchMemberLocation?

    enum CodingKeys: String, CodingKey {
        case id, initials, location
        case displayName = "display_name"
        case sharingEnabled = "sharing_enabled"
        case batteryPct = "battery_pct"
        case lastSeen = "last_seen"
    }
}

struct WatchCircleSnapshot: Codable {
    struct CircleInfo: Codable {
        let id: String
        let name: String
    }
    struct MeInfo: Codable {
        let memberId: String
        let displayName: String
        let sharingEnabled: Bool
        let wellnessCheckedInToday: Bool

        enum CodingKeys: String, CodingKey {
            case memberId = "member_id"
            case displayName = "display_name"
            case sharingEnabled = "sharing_enabled"
            case wellnessCheckedInToday = "wellness_checked_in_today"
        }
    }

    let circle: CircleInfo
    let me: MeInfo
    let members: [WatchFamilyMember]
}

final class WatchHubClient {
    static let shared = WatchHubClient()
    private let defaultsKey = "com.openmeerkat.circle.watch.creds"

    func loadCredentials() -> WatchCredentials {
        guard let data = UserDefaults.standard.data(forKey: defaultsKey),
              let creds = try? JSONDecoder().decode(WatchCredentials.self, from: data)
        else {
            return WatchCredentials()
        }
        return creds
    }

    func saveCredentials(_ creds: WatchCredentials) {
        if let data = try? JSONEncoder().encode(creds) {
            UserDefaults.standard.set(data, forKey: defaultsKey)
        }
    }

    func clearCredentials() {
        UserDefaults.standard.removeObject(forKey: defaultsKey)
    }

    func pairWithCode(_ code: String, hubUrl: String = "https://app.openmeerkat.com") async throws -> WatchCredentials {
        let clean = code.uppercased().filter { $0.isLetter || $0.isNumber }
        let payload: [String: Any] = [
            "code": clean,
            "platform": "watchos",
        ]
        let json = try await request(method: "POST", urlStr: "\(hubUrl)/api/v1/circles/watches/pair", token: nil, body: payload)
        let creds = WatchCredentials(
            hubUrl: hubUrl,
            checkinToken: json["checkin_token"] as? String ?? "",
            watchId: json["watch_id"] as? String ?? "",
            label: json["label"] as? String ?? "Apple Watch",
            circleName: json["circle_name"] as? String ?? "My Circle",
            memberName: json["member_name"] as? String ?? "Me",
            sharingEnabled: true
        )
        saveCredentials(creds)
        return creds
    }

    func sendCheckin(
        creds: WatchCredentials,
        lat: Double? = nil,
        lon: Double? = nil,
        accuracyM: Double? = nil,
        speedMps: Double? = nil,
        batteryPct: Double? = nil,
        charging: Bool? = nil,
        heartRateBpm: Int? = nil,
        kind: String = "checkin",
        note: String? = nil
    ) async throws -> String {
        var body: [String: Any] = ["kind": kind]
        if let lat, let lon {
            body["lat"] = lat
            body["lon"] = lon
        }
        if let accuracyM { body["accuracy_m"] = accuracyM }
        if let speedMps, speedMps >= 0 { body["speed_mps"] = speedMps }
        if let batteryPct { body["battery_pct"] = batteryPct }
        if let charging { body["charging"] = charging }
        if let heartRateBpm { body["heart_rate_bpm"] = heartRateBpm }
        if let note, !note.isEmpty { body["note"] = note }

        let json = try await request(
            method: "POST",
            urlStr: "\(creds.hubUrl)/api/v1/circles/watches/checkin",
            token: creds.checkinToken,
            body: body
        )
        let zone = json["zone"] as? String
        if kind == "sos" { return "SOS alert sent!" }
        if kind == "fall_alert" { return "Fall alert sent!" }
        if let zone, !zone.isEmpty { return "Updated at \(zone)" }
        return "Location shared ✓"
    }

    func fetchFamilySnapshot(creds: WatchCredentials) async throws -> WatchCircleSnapshot {
        guard let url = URL(string: "\(creds.hubUrl)/api/v1/circles/watches/me") else {
            throw URLError(.badURL)
        }
        var req = URLRequest(url: url)
        req.httpMethod = "GET"
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        req.setValue("Bearer \(creds.checkinToken)", forHTTPHeaderField: "Authorization")
        let (data, resp) = try await URLSession.shared.data(for: req)
        guard let http = resp as? HTTPURLResponse, (200...299).contains(http.statusCode) else {
            throw URLError(.badServerResponse)
        }
        return try JSONDecoder().decode(WatchCircleSnapshot.self, from: data)
    }

    private func request(
        method: String,
        urlStr: String,
        token: String?,
        body: [String: Any]?
    ) async throws -> [String: Any] {
        guard let url = URL(string: urlStr) else { throw URLError(.badURL) }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let token, !token.isEmpty {
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        if let body {
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, resp) = try await URLSession.shared.data(for: req)
        let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
        guard let http = resp as? HTTPURLResponse, (200...299).contains(http.statusCode) else {
            let detail = obj["detail"] as? String ?? "Request failed"
            throw NSError(domain: "MeerkatCircleWatch", code: (resp as? HTTPURLResponse)?.statusCode ?? 500, userInfo: [NSLocalizedDescriptionKey: detail])
        }
        return obj
    }
}

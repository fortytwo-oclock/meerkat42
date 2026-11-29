import 'dart:convert';

const String kDefaultHubUrl = 'https://app.openmeerkat.com';
const String kClerkProductionUrl = 'https://clerk.openmeerkat.com';
const String kOpenFreeMapLibertyStyle = 'https://tiles.openfreemap.org/styles/liberty';
const String kOpenFreeMapFiordStyle = 'https://tiles.openfreemap.org/styles/fiord';

Map<String, dynamic> decodeJsonObject(String raw) {
  if (raw.trim().isEmpty) return <String, dynamic>{};
  final decoded = jsonDecode(raw);
  if (decoded is Map<String, dynamic>) return decoded;
  return <String, dynamic>{};
}

class CircleConnectionConfig {
  const CircleConnectionConfig({
    this.hubBaseUrl = kDefaultHubUrl,
    this.hubToken = '',
    this.email = '',
    this.displayName = '',
    this.activeCircleId = '',
    this.checkinToken = '',
    this.nodeId = '',
    this.clientGroup = '',
    this.backgroundSharingEnabled = true,
    this.mapStyle = 'fiord',
  });

  final String hubBaseUrl;
  final String hubToken;
  final String email;
  final String displayName;
  final String activeCircleId;
  final String checkinToken;
  final String nodeId;
  final String clientGroup;
  final bool backgroundSharingEnabled;
  final String mapStyle; // 'liberty' | 'fiord'

  String get restBaseUrl {
    final trimmed = hubBaseUrl.trim().replaceAll(RegExp(r'/+$'), '');
    return trimmed.isEmpty ? kDefaultHubUrl : trimmed;
  }

  bool get isSignedIn => hubToken.trim().isNotEmpty;

  CircleConnectionConfig copyWith({
    String? hubBaseUrl,
    String? hubToken,
    String? email,
    String? displayName,
    String? activeCircleId,
    String? checkinToken,
    String? nodeId,
    String? clientGroup,
    bool? backgroundSharingEnabled,
    String? mapStyle,
  }) {
    return CircleConnectionConfig(
      hubBaseUrl: hubBaseUrl ?? this.hubBaseUrl,
      hubToken: hubToken ?? this.hubToken,
      email: email ?? this.email,
      displayName: displayName ?? this.displayName,
      activeCircleId: activeCircleId ?? this.activeCircleId,
      checkinToken: checkinToken ?? this.checkinToken,
      nodeId: nodeId ?? this.nodeId,
      clientGroup: clientGroup ?? this.clientGroup,
      backgroundSharingEnabled:
          backgroundSharingEnabled ?? this.backgroundSharingEnabled,
      mapStyle: mapStyle ?? this.mapStyle,
    );
  }

  Map<String, dynamic> toJson() => {
        'hub_base_url': hubBaseUrl,
        'hub_token': hubToken,
        'email': email,
        'display_name': displayName,
        'active_circle_id': activeCircleId,
        'checkin_token': checkinToken,
        'node_id': nodeId,
        'client_group': clientGroup,
        'background_sharing_enabled': backgroundSharingEnabled,
        'map_style': mapStyle,
      };

  factory CircleConnectionConfig.fromJson(Map<String, dynamic> json) {
    return CircleConnectionConfig(
      hubBaseUrl: (json['hub_base_url'] as String?) ?? kDefaultHubUrl,
      hubToken: (json['hub_token'] as String?) ?? '',
      email: (json['email'] as String?) ?? '',
      displayName: (json['display_name'] as String?) ?? '',
      activeCircleId: (json['active_circle_id'] as String?) ?? '',
      checkinToken: (json['checkin_token'] as String?) ?? '',
      nodeId: (json['node_id'] as String?) ?? '',
      clientGroup: (json['client_group'] as String?) ?? '',
      backgroundSharingEnabled: json['background_sharing_enabled'] != false,
      mapStyle: (json['map_style'] as String?) ?? 'fiord',
    );
  }
}

class MemberLocation {
  const MemberLocation({
    required this.lat,
    required this.lon,
    this.accuracyM,
    this.speedMps,
    this.zone,
    this.source,
    this.updatedAt,
  });

  final double lat;
  final double lon;
  final double? accuracyM;
  final double? speedMps;
  final String? zone;
  final String? source;
  final String? updatedAt;

  int? get speedMph {
    final s = speedMps;
    if (s == null || s < 0.9) return null;
    return (s * 2.23694).round();
  }

  factory MemberLocation.fromJson(Map<String, dynamic> json) {
    return MemberLocation(
      lat: (json['lat'] as num).toDouble(),
      lon: (json['lon'] as num).toDouble(),
      accuracyM: (json['accuracy_m'] as num?)?.toDouble(),
      speedMps: (json['speed_mps'] as num?)?.toDouble(),
      zone: json['zone'] as String?,
      source: json['source'] as String?,
      updatedAt: json['updated_at'] as String?,
    );
  }
}

class CircleWatchDevice {
  const CircleWatchDevice({
    required this.id,
    required this.label,
    required this.platform,
    required this.platformTitle,
    this.batteryPct,
    this.heartRateBpm,
    this.lastZone,
    this.lastSeen,
  });

  final String id;
  final String label;
  final String platform;
  final String platformTitle;
  final double? batteryPct;
  final int? heartRateBpm;
  final String? lastZone;
  final String? lastSeen;

  factory CircleWatchDevice.fromJson(Map<String, dynamic> json) {
    return CircleWatchDevice(
      id: (json['id'] as String?) ?? '',
      label: (json['label'] as String?) ?? 'Smartwatch',
      platform: (json['platform'] as String?) ?? 'watchos',
      platformTitle: (json['platform_title'] as String?) ?? 'Smartwatch',
      batteryPct: (json['battery_pct'] as num?)?.toDouble(),
      heartRateBpm: (json['heart_rate_bpm'] as num?)?.toInt(),
      lastZone: json['last_zone'] as String?,
      lastSeen: json['last_seen'] as String?,
    );
  }
}

class CircleIceCard {
  const CircleIceCard({
    this.bloodType,
    this.allergies,
    this.medications,
    this.doctorPhone,
    this.notes,
    this.hasInfo = false,
  });

  final String? bloodType;
  final String? allergies;
  final String? medications;
  final String? doctorPhone;
  final String? notes;
  final bool hasInfo;

  factory CircleIceCard.fromJson(Map<String, dynamic> json) {
    return CircleIceCard(
      bloodType: json['blood_type'] as String?,
      allergies: json['allergies'] as String?,
      medications: json['medications'] as String?,
      doctorPhone: json['doctor_phone'] as String?,
      notes: json['notes'] as String?,
      hasInfo: json['has_info'] == true,
    );
  }
}

class WatchPairCodeInfo {
  const WatchPairCodeInfo({
    required this.code,
    required this.formattedCode,
    required this.expiresAt,
    required this.platformHint,
    required this.labelHint,
  });

  final String code;
  final String formattedCode;
  final String expiresAt;
  final String platformHint;
  final String labelHint;

  factory WatchPairCodeInfo.fromJson(Map<String, dynamic> json) {
    final raw = (json['code'] as String?) ?? '';
    return WatchPairCodeInfo(
      code: raw,
      formattedCode: (json['formatted_code'] as String?) ?? raw,
      expiresAt: (json['expires_at'] as String?) ?? '',
      platformHint: (json['platform_hint'] as String?) ?? 'watchos',
      labelHint: (json['label_hint'] as String?) ?? 'Smartwatch',
    );
  }
}

class CircleMember {
  const CircleMember({
    required this.id,
    required this.displayName,
    required this.email,
    required this.initials,
    required this.avatarColor,
    required this.role,
    required this.isPayer,
    required this.sharingEnabled,
    required this.status,
    this.teenDriverEnabled = false,
    this.maxSpeedMph,
    this.speedOverLimitMph = 10.0,
    this.curfewEnabled = false,
    this.curfewStart,
    this.curfewEnd,
    this.lowBatteryAlertEnabled = true,
    this.lowBatteryThreshold = 15,
    this.nightWanderEnabled = false,
    this.nightWanderStart,
    this.nightWanderEnd,
    this.wellnessCheckinEnabled = false,
    this.wellnessCutoffTime,
    this.wellnessCheckedInToday = false,
    this.expectedPlaceName,
    this.expectedByTime,
    this.ice = const CircleIceCard(),
    this.watches = const [],
    this.heartRateBpm,
    this.nodeId,
    this.platform,
    this.lastSeen,
    this.batteryPct,
    this.batteryCharging,
    this.location,
  });

  final String id;
  final String displayName;
  final String email;
  final String initials;
  final String avatarColor;
  final String role;
  final bool isPayer;
  final bool sharingEnabled;
  final bool teenDriverEnabled;
  final double? maxSpeedMph;
  final double speedOverLimitMph;
  final bool curfewEnabled;
  final String? curfewStart;
  final String? curfewEnd;
  final bool lowBatteryAlertEnabled;
  final int lowBatteryThreshold;
  final bool nightWanderEnabled;
  final String? nightWanderStart;
  final String? nightWanderEnd;
  final bool wellnessCheckinEnabled;
  final String? wellnessCutoffTime;
  final bool wellnessCheckedInToday;
  final String? expectedPlaceName;
  final String? expectedByTime;
  final CircleIceCard ice;
  final List<CircleWatchDevice> watches;
  final int? heartRateBpm;
  final String status;
  final String? nodeId;
  final String? platform;
  final String? lastSeen;
  final double? batteryPct;
  final bool? batteryCharging;
  final MemberLocation? location;

  factory CircleMember.fromJson(Map<String, dynamic> json) {
    final locRaw = json['location'];
    final iceRaw = json['ice'];
    final watchesRaw = json['watches'] as List<dynamic>? ?? const [];
    return CircleMember(
      id: (json['id'] as String?) ?? '',
      displayName: (json['display_name'] as String?) ?? 'Member',
      email: (json['email'] as String?) ?? '',
      initials: (json['initials'] as String?) ?? 'MC',
      avatarColor: (json['avatar_color'] as String?) ?? '#10b981',
      role: (json['role'] as String?) ?? 'member',
      isPayer: json['is_payer'] == true,
      sharingEnabled: json['sharing_enabled'] != false,
      teenDriverEnabled: json['teen_driver_enabled'] == true,
      maxSpeedMph: (json['max_speed_mph'] as num?)?.toDouble(),
      speedOverLimitMph:
          (json['speed_over_limit_mph'] as num?)?.toDouble() ?? 10.0,
      curfewEnabled: json['curfew_enabled'] == true,
      curfewStart: json['curfew_start'] as String?,
      curfewEnd: json['curfew_end'] as String?,
      lowBatteryAlertEnabled: json['low_battery_alert_enabled'] != false,
      lowBatteryThreshold: (json['low_battery_threshold'] as num?)?.toInt() ?? 15,
      nightWanderEnabled: json['night_wander_enabled'] == true,
      nightWanderStart: json['night_wander_start'] as String?,
      nightWanderEnd: json['night_wander_end'] as String?,
      wellnessCheckinEnabled: json['wellness_checkin_enabled'] == true,
      wellnessCutoffTime: json['wellness_cutoff_time'] as String?,
      wellnessCheckedInToday: json['wellness_checked_in_today'] == true,
      expectedPlaceName: json['expected_place_name'] as String?,
      expectedByTime: json['expected_by_time'] as String?,
      ice: iceRaw is Map<String, dynamic>
          ? CircleIceCard.fromJson(iceRaw)
          : const CircleIceCard(),
      watches: watchesRaw
          .whereType<Map<String, dynamic>>()
          .map(CircleWatchDevice.fromJson)
          .toList(),
      heartRateBpm: (json['heart_rate_bpm'] as num?)?.toInt(),
      status: (json['status'] as String?) ?? 'UNKNOWN',
      nodeId: json['node_id'] as String?,
      platform: json['platform'] as String?,
      lastSeen: json['last_seen'] as String?,
      batteryPct: (json['battery_pct'] as num?)?.toDouble(),
      batteryCharging: json['battery_charging'] as bool?,
      location: locRaw is Map<String, dynamic> &&
              locRaw['lat'] != null &&
              locRaw['lon'] != null
          ? MemberLocation.fromJson(locRaw)
          : null,
    );
  }
}

class DrivingIncident {
  const DrivingIncident({
    required this.id,
    required this.kind,
    required this.message,
    required this.createdAt,
    this.roadOrZone,
    this.lat,
    this.lon,
  });

  final String id;
  final String kind;
  final String message;
  final String createdAt;
  final String? roadOrZone;
  final double? lat;
  final double? lon;

  factory DrivingIncident.fromJson(Map<String, dynamic> json) {
    return DrivingIncident(
      id: (json['id'] as String?) ?? '',
      kind: (json['kind'] as String?) ?? 'speeding',
      message: (json['message'] as String?) ?? '',
      createdAt: (json['created_at'] as String?) ?? '',
      roadOrZone: json['road_or_zone'] as String?,
      lat: (json['lat'] as num?)?.toDouble(),
      lon: (json['lon'] as num?)?.toDouble(),
    );
  }
}

class DrivingSummary {
  const DrivingSummary({
    required this.memberId,
    required this.displayName,
    required this.teenDriverEnabled,
    required this.safetyScore,
    required this.topSpeedMph,
    required this.totalMiles,
    required this.speedingCount,
    required this.curfewCount,
    required this.incidents,
    this.maxSpeedMph,
    this.speedOverLimitMph = 10.0,
  });

  final String memberId;
  final String displayName;
  final bool teenDriverEnabled;
  final double? maxSpeedMph;
  final double speedOverLimitMph;
  final int safetyScore;
  final double topSpeedMph;
  final double totalMiles;
  final int speedingCount;
  final int curfewCount;
  final List<DrivingIncident> incidents;

  factory DrivingSummary.fromJson(Map<String, dynamic> json) {
    final rawInc = json['incidents'] as List<dynamic>? ?? const [];
    return DrivingSummary(
      memberId: (json['member_id'] as String?) ?? '',
      displayName: (json['display_name'] as String?) ?? '',
      teenDriverEnabled: json['teen_driver_enabled'] == true,
      maxSpeedMph: (json['max_speed_mph'] as num?)?.toDouble(),
      speedOverLimitMph:
          (json['speed_over_limit_mph'] as num?)?.toDouble() ?? 10.0,
      safetyScore: (json['safety_score'] as num?)?.toInt() ?? 100,
      topSpeedMph: (json['top_speed_mph'] as num?)?.toDouble() ?? 0.0,
      totalMiles: (json['total_miles'] as num?)?.toDouble() ?? 0.0,
      speedingCount: (json['speeding_count'] as num?)?.toInt() ?? 0,
      curfewCount: (json['curfew_count'] as num?)?.toInt() ?? 0,
      incidents: rawInc
          .whereType<Map<String, dynamic>>()
          .map(DrivingIncident.fromJson)
          .toList(),
    );
  }
}

class CirclePlace {
  const CirclePlace({
    required this.id,
    required this.name,
    required this.lat,
    required this.lon,
    required this.radiusM,
    required this.alertOnEnter,
    required this.alertOnExit,
    this.maxSpeedMph,
  });

  final String id;
  final String name;
  final double lat;
  final double lon;
  final double radiusM;
  final bool alertOnEnter;
  final bool alertOnExit;
  final double? maxSpeedMph;

  factory CirclePlace.fromJson(Map<String, dynamic> json) {
    return CirclePlace(
      id: (json['id'] as String?) ?? '',
      name: (json['name'] as String?) ?? 'Place',
      lat: (json['lat'] as num).toDouble(),
      lon: (json['lon'] as num).toDouble(),
      radiusM: (json['radius_m'] as num?)?.toDouble() ?? 200.0,
      alertOnEnter: json['alert_on_enter'] != false,
      alertOnExit: json['alert_on_exit'] != false,
      maxSpeedMph: (json['max_speed_mph'] as num?)?.toDouble(),
    );
  }
}

class CircleEventItem {
  const CircleEventItem({
    required this.id,
    required this.kind,
    required this.message,
    required this.createdAt,
    this.placeName,
    this.lat,
    this.lon,
  });

  final String id;
  final String kind;
  final String message;
  final String createdAt;
  final String? placeName;
  final double? lat;
  final double? lon;

  factory CircleEventItem.fromJson(Map<String, dynamic> json) {
    return CircleEventItem(
      id: (json['id'] as String?) ?? '',
      kind: (json['kind'] as String?) ?? 'checkin',
      message: (json['message'] as String?) ?? '',
      createdAt: (json['created_at'] as String?) ?? '',
      placeName: json['place_name'] as String?,
      lat: (json['lat'] as num?)?.toDouble(),
      lon: (json['lon'] as num?)?.toDouble(),
    );
  }
}

class BreadcrumbPoint {
  const BreadcrumbPoint({
    required this.lat,
    required this.lon,
    required this.ts,
    this.batteryPct,
    this.zone,
  });

  final double lat;
  final double lon;
  final String ts;
  final double? batteryPct;
  final String? zone;

  factory BreadcrumbPoint.fromJson(Map<String, dynamic> json) {
    return BreadcrumbPoint(
      lat: (json['lat'] as num).toDouble(),
      lon: (json['lon'] as num).toDouble(),
      ts: (json['ts'] as String?) ?? '',
      batteryPct: (json['battery_pct'] as num?)?.toDouble(),
      zone: json['zone'] as String?,
    );
  }
}

class CircleDetail {
  const CircleDetail({
    required this.id,
    required this.name,
    required this.inviteCode,
    required this.clientGroup,
    required this.planTier,
    required this.planTitle,
    required this.historyHours,
    required this.memberCount,
    required this.maxMembers,
    required this.seatsRemaining,
    required this.isPayer,
    required this.myMemberId,
    required this.mySharingEnabled,
    required this.members,
    required this.places,
    required this.recentEvents,
    this.myNodeId,
  });

  final String id;
  final String name;
  final String inviteCode;
  final String clientGroup;
  final String planTier;
  final String planTitle;
  final int historyHours;
  final int memberCount;
  final int maxMembers;
  final int seatsRemaining;
  final bool isPayer;
  final String myMemberId;
  final String? myNodeId;
  final bool mySharingEnabled;
  final List<CircleMember> members;
  final List<CirclePlace> places;
  final List<CircleEventItem> recentEvents;

  String get formattedInviteCode => inviteCode.length == 6
      ? '${inviteCode.substring(0, 3)} · ${inviteCode.substring(3)}'
      : inviteCode;

  factory CircleDetail.fromJson(Map<String, dynamic> json) {
    final plan = json['plan'] as Map<String, dynamic>? ?? const {};
    final rawMembers = json['members'] as List<dynamic>? ?? const [];
    final rawPlaces = json['places'] as List<dynamic>? ?? const [];
    final rawEvents = json['recent_events'] as List<dynamic>? ?? const [];
    return CircleDetail(
      id: (json['id'] as String?) ?? '',
      name: (json['name'] as String?) ?? 'Family Circle',
      inviteCode: (json['invite_code'] as String?) ?? '',
      clientGroup: (json['client_group'] as String?) ?? 'family',
      planTier: (plan['tier'] as String?) ?? 'free',
      planTitle: (plan['title'] as String?) ?? 'Starter Preview',
      historyHours: (plan['history_hours'] as num?)?.toInt() ?? 24,
      memberCount: (json['member_count'] as num?)?.toInt() ?? rawMembers.length,
      maxMembers: (json['max_members'] as num?)?.toInt() ?? 2,
      seatsRemaining: (json['seats_remaining'] as num?)?.toInt() ?? 0,
      isPayer: json['is_payer'] == true,
      myMemberId: (json['my_member_id'] as String?) ?? '',
      myNodeId: json['my_node_id'] as String?,
      mySharingEnabled: json['my_sharing_enabled'] != false,
      members: rawMembers
          .whereType<Map<String, dynamic>>()
          .map(CircleMember.fromJson)
          .toList(),
      places: rawPlaces
          .whereType<Map<String, dynamic>>()
          .map(CirclePlace.fromJson)
          .toList(),
      recentEvents: rawEvents
          .whereType<Map<String, dynamic>>()
          .map(CircleEventItem.fromJson)
          .toList(),
    );
  }
}

class CirclePlanSpec {
  const CirclePlanSpec({
    required this.tier,
    required this.title,
    required this.maxMembers,
    required this.monthlyPriceUsd,
    required this.yearlyPriceUsd,
    required this.monthlySku,
    required this.yearlySku,
    required this.summary,
    required this.highlights,
  });

  final String tier;
  final String title;
  final int maxMembers;
  final double monthlyPriceUsd;
  final double yearlyPriceUsd;
  final String monthlySku;
  final String yearlySku;
  final String summary;
  final List<String> highlights;
}

const List<CirclePlanSpec> kCirclePlans = [
  CirclePlanSpec(
    tier: 'family_circle',
    title: 'Family Circle',
    maxMembers: 6,
    monthlyPriceUsd: 4.99,
    yearlyPriceUsd: 49.0,
    monthlySku: 'openmeerkat_family_circle_monthly',
    yearlySku: 'openmeerkat_family_circle_yearly',
    summary: 'Up to 6 people · 1 person pays, 5 join free',
    highlights: [
      'Up to 6 people with 6-char invite code',
      'Unlimited Places geofencing & alerts',
      '7-day GPS breadcrumbs & screen-off check-ins',
    ],
  ),
  CirclePlanSpec(
    tier: 'extended_circle',
    title: 'Extended Circle',
    maxMembers: 15,
    monthlyPriceUsd: 8.99,
    yearlyPriceUsd: 89.0,
    monthlySku: 'openmeerkat_extended_circle_monthly',
    yearlySku: 'openmeerkat_extended_circle_yearly',
    summary: 'Up to 15 people · 1 person pays, 14 join free',
    highlights: [
      'Up to 15 people across up to 5 circles',
      'Unlimited Places geofencing & SOS alerts',
      '30-day extended GPS breadcrumb history',
    ],
  ),
];

class InvitePreviewInfo {
  const InvitePreviewInfo({
    required this.inviteCode,
    required this.circleName,
    required this.organizerName,
    required this.memberCount,
    required this.maxMembers,
    required this.isFull,
  });

  final String inviteCode;
  final String circleName;
  final String organizerName;
  final int memberCount;
  final int maxMembers;
  final bool isFull;

  factory InvitePreviewInfo.fromJson(Map<String, dynamic> json) {
    return InvitePreviewInfo(
      inviteCode: (json['invite_code'] as String?) ?? '',
      circleName: (json['circle_name'] as String?) ?? '',
      organizerName: (json['organizer_name'] as String?) ?? '',
      memberCount: (json['member_count'] as num?)?.toInt() ?? 0,
      maxMembers: (json['max_members'] as num?)?.toInt() ?? 6,
      isFull: json['is_full'] == true,
    );
  }
}

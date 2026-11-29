import Toybox.Application;
import Toybox.Communications;
import Toybox.Lang;
import Toybox.System;

class HubBridge {
    private var _onStatus as Method;

    function initialize(onStatus as Method) {
        _onStatus = onStatus;
    }

    function getHubUrl() as String {
        var u = Application.Properties.getValue("hubUrl");
        if (u instanceof String && u.length() > 8) {
            return u;
        }
        return "https://app.openmeerkat.com";
    }

    function getToken() as String {
        var t = Application.Properties.getValue("watchToken");
        return (t instanceof String) ? t : "";
    }

    function pairIfNeeded() as Void {
        if (getToken().length() > 0) {
            return;
        }
        var code = Application.Properties.getValue("pairCode");
        if (!(code instanceof String) || code.length() != 6) {
            _onStatus.invoke("Set 6-letter code\nin Connect IQ");
            return;
        }
        _onStatus.invoke("Pairing Garmin…");
        var url = getHubUrl() + "/api/v1/circles/watches/pair";
        var params = {
            "code" => code.toUpper(),
            "platform" => "garmin"
        };
        var options = {
            :method => Communications.HTTP_REQUEST_METHOD_POST,
            :headers => {
                "Content-Type" => Communications.REQUEST_CONTENT_TYPE_JSON
            },
            :responseType => Communications.HTTP_RESPONSE_CONTENT_TYPE_JSON
        };
        Communications.makeWebRequest(url, params, options, method(:onPairResponse));
    }

    function onPairResponse(responseCode as Number, data as Dictionary or String or Null) as Void {
        if (responseCode >= 200 && responseCode < 300 && data instanceof Dictionary) {
            var token = data["checkin_token"];
            var cname = data["circle_name"];
            if (token instanceof String && token.length() > 0) {
                Application.Properties.setValue("watchToken", token);
                if (cname instanceof String) {
                    Application.Properties.setValue("circleName", cname);
                }
                Application.Properties.setValue("pairCode", "");
                _onStatus.invoke("Paired ✓");
                return;
            }
        }
        _onStatus.invoke("Pair failed (" + responseCode.toString() + ")");
    }

    function sendCheckin(
        lat as Double or Null,
        lon as Double or Null,
        speedMps as Float or Null,
        heartRate as Number or Null,
        kind as String,
        note as String or Null
    ) as Void {
        var token = getToken();
        if (token.length() == 0) {
            pairIfNeeded();
            return;
        }

        var stats = System.getSystemStats();
        var body = {
            "kind" => kind,
            "battery_pct" => stats.battery,
            "charging" => stats.charging
        };
        if (lat != null && lon != null) {
            body["lat"] = lat;
            body["lon"] = lon;
        }
        if (speedMps != null && speedMps >= 0.0f) {
            body["speed_mps"] = speedMps;
        }
        if (heartRate != null && heartRate > 0) {
            body["heart_rate_bpm"] = heartRate;
        }
        if (note != null && note.length() > 0) {
            body["note"] = note;
        }

        var url = getHubUrl() + "/api/v1/circles/watches/checkin";
        var options = {
            :method => Communications.HTTP_REQUEST_METHOD_POST,
            :headers => {
                "Content-Type" => Communications.REQUEST_CONTENT_TYPE_JSON,
                "Authorization" => "Bearer " + token
            },
            :responseType => Communications.HTTP_RESPONSE_CONTENT_TYPE_JSON
        };
        Communications.makeWebRequest(url, body, options, method(:onCheckinResponse));
    }

    function onCheckinResponse(responseCode as Number, data as Dictionary or String or Null) as Void {
        if (responseCode >= 200 && responseCode < 300 && data instanceof Dictionary) {
            var emergency = data["emergency_message"];
            if (emergency instanceof String && emergency.length() > 0) {
                _onStatus.invoke("SOS SENT!");
                return;
            }
            var zone = data["zone"];
            if (zone instanceof String && zone.length() > 0) {
                _onStatus.invoke("At " + zone + " ✓");
                return;
            }
            _onStatus.invoke("Shared ✓");
            return;
        }
        _onStatus.invoke("Sync err " + responseCode.toString());
    }
}

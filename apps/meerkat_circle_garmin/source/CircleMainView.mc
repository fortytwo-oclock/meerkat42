import Toybox.Activity;
import Toybox.Application;
import Toybox.Graphics;
import Toybox.Lang;
import Toybox.Position;
import Toybox.System;
import Toybox.Timer;
import Toybox.WatchUi;

class CircleMainView extends WatchUi.View {
    public var statusText as String = "Ready";
    public var confirmSos as Boolean = false;
    public var lastLat as Double or Null = null;
    public var lastLon as Double or Null = null;
    public var lastSpeedMps as Float or Null = null;
    public var lastHeartRate as Number or Null = null;

    private var _bridge as HubBridge;
    private var _timer as Timer.Timer;

    function initialize() {
        View.initialize();
        _bridge = new HubBridge(method(:setStatus));
        _timer = new Timer.Timer();
    }

    function onShow() as Void {
        _bridge.pairIfNeeded();
        Position.enableLocationEvents(Position.LOCATION_CONTINUOUS, method(:onPosition));
        _timer.start(method(:onPeriodicTick), 60000, true);
    }

    function onHide() as Void {
        _timer.stop();
        Position.enableLocationEvents(Position.LOCATION_DISABLE, method(:onPosition));
    }

    function setStatus(msg as String) as Void {
        statusText = msg;
        WatchUi.requestUpdate();
    }

    function onPosition(info as Position.Info) as Void {
        if (info.position != null) {
            var deg = info.position.toDegrees();
            lastLat = deg[0];
            lastLon = deg[1];
        }
        lastSpeedMps = info.speed;
        var act = Activity.getActivityInfo();
        if (act != null) {
            lastHeartRate = act.currentHeartRate;
        }
        WatchUi.requestUpdate();
    }

    function onPeriodicTick() as Void {
        if (lastLat != null && lastLon != null) {
            _bridge.sendCheckin(lastLat, lastLon, lastSpeedMps, lastHeartRate, "checkin", null);
        }
    }

    function sendImHere() as Void {
        confirmSos = false;
        setStatus("Sending I'm Here…");
        _bridge.sendCheckin(lastLat, lastLon, lastSpeedMps, lastHeartRate, "wellness_ok", "I'm Here ✓");
    }

    function triggerSos() as Void {
        if (!confirmSos) {
            confirmSos = true;
            setStatus("Press MENU again\nfor SOS");
            return;
        }
        confirmSos = false;
        setStatus("Sending SOS…");
        _bridge.sendCheckin(lastLat, lastLon, lastSpeedMps, lastHeartRate, "sos", "Emergency SOS from Garmin!");
    }

    function onUpdate(dc as Dc) as Void {
        dc.setColor(Graphics.COLOR_BLACK, Graphics.COLOR_BLACK);
        dc.clear();

        var w = dc.getWidth();
        var h = dc.getHeight();
        var stats = System.getSystemStats();
        var cname = Application.Properties.getValue("circleName");
        var title = (cname instanceof String && cname.length() > 0) ? cname : "Meerkat Circle";

        dc.setColor(Graphics.COLOR_GREEN, Graphics.COLOR_TRANSPARENT);
        dc.drawText(w / 2, h * 15 / 100, Graphics.FONT_SMALL, title, Graphics.TEXT_JUSTIFY_CENTER);

        dc.setColor(confirmSos ? Graphics.COLOR_RED : Graphics.COLOR_WHITE, Graphics.COLOR_TRANSPARENT);
        dc.drawText(w / 2, h * 36 / 100, Graphics.FONT_MEDIUM, statusText, Graphics.TEXT_JUSTIFY_CENTER);

        var gpsText = (lastLat != null) ? "GPS Lock ✓" : "Finding GPS…";
        var hrText = (lastHeartRate != null) ? (" · " + lastHeartRate.toString() + " bpm") : "";
        var battText = " · " + stats.battery.format("%d") + "%";

        dc.setColor(Graphics.COLOR_LT_GRAY, Graphics.COLOR_TRANSPARENT);
        dc.drawText(w / 2, h * 62 / 100, Graphics.FONT_XTINY, gpsText + hrText + battText, Graphics.TEXT_JUSTIFY_CENTER);
        dc.drawText(w / 2, h * 78 / 100, Graphics.FONT_XTINY, "SELECT: I'm Here | MENU: SOS", Graphics.TEXT_JUSTIFY_CENTER);
    }
}

class CircleInputDelegate extends WatchUi.BehaviorDelegate {
    private var _view as CircleMainView;

    function initialize(view as CircleMainView) {
        BehaviorDelegate.initialize();
        _view = view;
    }

    function onSelect() as Boolean {
        _view.sendImHere();
        return true;
    }

    function onMenu() as Boolean {
        _view.triggerSos();
        return true;
    }
}

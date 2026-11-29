import Toybox.Application;
import Toybox.Lang;
import Toybox.WatchUi;

class MeerkatCircleApp extends Application.AppBase {
    private var _view as CircleMainView or Null = null;

    function initialize() {
        AppBase.initialize();
    }

    function getInitialView() as [Views] or [Views, InputDelegates] {
        _view = new CircleMainView();
        return [_view, new CircleInputDelegate(_view)];
    }

    function onSettingsChanged() as Void {
        if (_view != null) {
            _view.onShow();
        }
    }
}

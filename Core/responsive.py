"""Screen-aware window sizing shared by PyForge windows."""

from PySide6.QtCore import QObject, QEvent, QTimer
from PySide6.QtWidgets import QApplication


class _ScreenResizeWatcher(QObject):
    """Keep a window usable when it is moved to another display."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self._connected_handle = None
        window.installEventFilter(self)
        self._connect_screen()

    def eventFilter(self, watched, event):
        if watched is self.window and event.type() == QEvent.Type.Show:
            QTimer.singleShot(0, self._connect_screen)
        return super().eventFilter(watched, event)

    def _connect_screen(self):
        handle = self.window.windowHandle()
        if handle is not None and handle is not self._connected_handle:
            handle.screenChanged.connect(self._screen_changed)
            self._connected_handle = handle

    def _screen_changed(self, _screen):
        QTimer.singleShot(0, lambda: fit_window_to_screen(self.window, recenter=False))


def fit_window_to_screen(window, recenter=True):
    """Fit a window to the screen it currently occupies.

    Sizes are based on available geometry, so taskbars and desktop panels
    are respected. Minimum sizes are reduced on compact displays instead
    of forcing the window beyond the screen bounds.
    """
    app = QApplication.instance()
    if app is None:
        return

    handle = window.windowHandle()
    screen = handle.screen() if handle is not None else None
    if screen is None:
        screen = app.primaryScreen()
    if screen is None:
        return

    area = screen.availableGeometry()
    target_width = max(1, int(area.width() * 0.94))
    target_height = max(1, int(area.height() * 0.92))

    # Do not let Designer's fixed-size properties prevent compact layouts.
    window.setMaximumSize(16777215, 16777215)
    window.setMinimumSize(min(320, target_width), min(300, target_height))

    current = window.size()
    width = min(max(current.width(), min(900, target_width)), target_width)
    height = min(max(current.height(), min(620, target_height)), target_height)
    window.resize(width, height)

    if recenter:
        frame = window.frameGeometry()
        frame.moveCenter(area.center())
        window.move(frame.topLeft())


def prepare_responsive_window(window):
    """Apply initial sizing and watch for external-display changes."""
    fit_window_to_screen(window)
    if not hasattr(window, "_pyforge_screen_watcher"):
        watcher = _ScreenResizeWatcher(window)
        window._pyforge_screen_watcher = watcher
    return window

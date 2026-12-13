"""Small-screen helpers shared by PyForge's desktop windows.

The helper keeps the current Qt Widgets UI usable when a window is resized
onto a narrow display. It does not pretend that the desktop UI is already a
touch-first Android interface.
"""

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QDockWidget, QMainWindow


class ResponsiveWindowController(QObject):
    """Adjust initial window size and dock placement for narrow displays."""

    COMPACT_BREAKPOINT = 720
    MINIMUM_WIDTH = 320
    MINIMUM_HEIGHT = 360

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self._compact = None
        window.installEventFilter(self)
        self._fit_to_available_screen()
        self._apply_for_width(window.width())

    def _fit_to_available_screen(self):
        screen = self.window.screen()
        if screen is None:
            screen = self.window.primaryScreen() if hasattr(
                self.window, "primaryScreen"
            ) else None
        if screen is None:
            return

        available = screen.availableGeometry()
        width = min(max(self.window.width(), self.MINIMUM_WIDTH), available.width())
        height = min(max(self.window.height(), self.MINIMUM_HEIGHT), available.height())
        self.window.setMinimumSize(
            min(self.MINIMUM_WIDTH, available.width()),
            min(self.MINIMUM_HEIGHT, available.height()),
        )
        # Some Designer dialogs had equal minimum and maximum sizes. Remove
        # those caps so they can fit a phone-sized or externally attached screen.
        self.window.setMaximumSize(16777215, 16777215)
        self.window.resize(width, height)

    def eventFilter(self, watched, event):
        if watched is self.window and event.type() == QEvent.Type.Resize:
            self._apply_for_width(self.window.width())
        return super().eventFilter(watched, event)

    def _apply_for_width(self, width):
        compact = width < self.COMPACT_BREAKPOINT
        if compact == self._compact:
            return
        self._compact = compact

        if not isinstance(self.window, QMainWindow):
            return

        file_dock = self.window.findChild(QDockWidget, "FileTREEDOCK")
        terminal_dock = self.window.findChild(QDockWidget, "TerminalAppsDock")
        if file_dock is None:
            return

        if compact:
            # On narrow displays the file browser becomes a tab beside the
            # terminal instead of permanently consuming editor width.
            self.window.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, file_dock)
            if terminal_dock is not None:
                self.window.tabifyDockWidget(terminal_dock, file_dock)
        else:
            self.window.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, file_dock)
            if terminal_dock is not None:
                self.window.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, terminal_dock)
            file_dock.show()
            if terminal_dock is not None:
                terminal_dock.show()


def configure_responsive_window(window):
    """Attach and retain a responsive controller for a Qt window."""
    controller = ResponsiveWindowController(window)
    window._pyforge_responsive_controller = controller
    return controller

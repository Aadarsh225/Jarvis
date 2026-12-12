"""JARVIS entry point.

    python main.py             open the JARVIS window
    python main.py --startup   start quietly in the tray (used by "Start with Windows")
"""

from __future__ import annotations

import sys


def main() -> int:
    from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

    from jarvis.app.security_checks import ADMIN_REFUSAL, running_as_admin
    from jarvis.app.single_instance import SingleInstance, keep_responsive_in_background
    from jarvis.ui.styles import STYLESHEET

    startup = "--startup" in sys.argv[1:]
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("JARVIS")
    app.setStyleSheet(STYLESHEET)  # theme every window, dialog and message box

    if running_as_admin():
        QMessageBox.critical(None, "JARVIS", ADMIN_REFUSAL)
        return 1

    instance = SingleInstance()
    if instance.already_running:
        if not startup:
            QMessageBox.information(
                None, "JARVIS", "JARVIS is already running. Look for its icon in the taskbar tray."
            )
        return 0

    keep_responsive_in_background()  # keep listening fast while hidden in the tray

    from jarvis.app.application import JarvisController, build_services
    from jarvis.app.autostart import Autostart
    from jarvis.app.preferences import Preferences
    from jarvis.ui.main_window import MainWindow

    controller = JarvisController(build_services())
    window = MainWindow(controller, Preferences.load(), Autostart())
    # Closing the window keeps JARVIS in the tray; it exits from the tray menu
    # or when Windows signs out / shuts down.
    app.setQuitOnLastWindowClosed(not QSystemTrayIcon.isSystemTrayAvailable())
    app.aboutToQuit.connect(controller.shutdown)

    def on_windows_session_end(_manager) -> None:
        # Windows is signing out or shutting down: never block it, just stop cleanly.
        window.allow_close()
        controller.shutdown()

    app.commitDataRequest.connect(on_windows_session_end)
    if startup:
        window.start_in_tray()
    else:
        window.show()
    code = app.exec()
    instance.release()
    return code


if __name__ == "__main__":
    sys.exit(main())

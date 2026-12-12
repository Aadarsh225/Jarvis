"""JARVIS entry point. Start it with start_jarvis.bat (or: python main.py).

Closing the window quits JARVIS.
"""

from __future__ import annotations

import sys


def main() -> int:
    from PySide6.QtWidgets import QApplication, QMessageBox

    from jarvis.app.security_checks import ADMIN_REFUSAL, running_as_admin
    from jarvis.app.single_instance import SingleInstance, keep_responsive_in_background
    from jarvis.ui.styles import STYLESHEET

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("JARVIS")
    app.setStyleSheet(STYLESHEET)  # theme every window, dialog and message box

    if running_as_admin():
        QMessageBox.critical(None, "JARVIS", ADMIN_REFUSAL)
        return 1

    instance = SingleInstance()
    if instance.already_running:
        QMessageBox.information(None, "JARVIS", "JARVIS is already running.")
        return 0

    keep_responsive_in_background()  # stay fast while minimised

    from jarvis.app.application import JarvisController, build_services
    from jarvis.app.preferences import Preferences
    from jarvis.ui.main_window import MainWindow

    controller = JarvisController(build_services())
    window = MainWindow(controller, Preferences.load())
    app.setQuitOnLastWindowClosed(True)
    app.aboutToQuit.connect(controller.shutdown)

    def on_windows_session_end(_manager) -> None:
        # Windows is signing out or shutting down: never block it, just stop cleanly.
        window.allow_close()
        controller.shutdown()

    app.commitDataRequest.connect(on_windows_session_end)
    window.show()
    code = app.exec()
    instance.release()
    return code


if __name__ == "__main__":
    sys.exit(main())

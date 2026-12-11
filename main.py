"""JARVIS entry point."""

from __future__ import annotations

import sys


def main() -> int:
    from PySide6.QtWidgets import QApplication, QMessageBox

    from jarvis.app.security_checks import ADMIN_REFUSAL, running_as_admin

    from jarvis.ui.styles import STYLESHEET

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("JARVIS")
    app.setStyleSheet(STYLESHEET)  # theme every window, dialog and message box

    if running_as_admin():
        QMessageBox.critical(None, "JARVIS", ADMIN_REFUSAL)
        return 1

    from jarvis.app.application import JarvisController, build_services
    from jarvis.ui.main_window import MainWindow

    controller = JarvisController(build_services())
    window = MainWindow(controller)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

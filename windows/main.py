import sys
from pathlib import Path

if __package__ in (None, "") and not getattr(sys, "frozen", False):
    sys.path.insert(
        0,
        str(Path(__file__).resolve().parent.parent)
    )

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication
from windows.ui.main_window import MainWindow


def main():
    app = QApplication(sys.argv)

    app.setApplicationName("Cinema Ticket Assistant")
    app.setApplicationVersion("0.1.0")
    app.setOrganizationName("CinemaTicketAssistant")

    # Keep the same original icon in source and frozen Windows builds.
    if getattr(sys, "frozen", False):
        icon_path = Path(sys._MEIPASS) / "assets" / "CinemaTicketAssistant.ico"
    else:
        icon_path = Path(__file__).resolve().parent / "packaging" / "CinemaTicketAssistant.ico"
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    window.show()
    window.set_browser_mode("DETACHED")

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

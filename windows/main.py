import sys

from PySide6.QtWidgets import QApplication
from ui.main_window import MainWindow


def main():
    app = QApplication(sys.argv)

    app.setApplicationName("Cinema Ticket Assistant")
    app.setApplicationVersion("0.1.0")
    app.setOrganizationName("CinemaTicketAssistant")

    window = MainWindow()
    window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

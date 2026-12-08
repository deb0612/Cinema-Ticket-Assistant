
import re
from datetime import datetime

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices
from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QSplitter,
    QToolBar,
    QStatusBar,
)
from PySide6.QtWebEngineWidgets import QWebEngineView


VERSION = "0.1.0"

CINEMAS = {
    "威秀影城": "https://www.vscinemas.com.tw/",
    "秀泰影城": "https://www.showtimes.com.tw/",
}


class MainWindow(QMainWindow):

    def __init__(self):
        super().__init__()

        self.setWindowTitle(
            f"Cinema Ticket Assistant v{VERSION}"
        )
        self.resize(1500, 950)
        self.setMinimumSize(1000, 650)

        self.create_toolbar()
        self.create_main_layout()
        self.create_status_bar()
        self.connect_browser_signals()
        self.apply_styles()

        self.write_log("Cinema Ticket Assistant initialized")
        self.write_log(f"Windows version: {VERSION}")
        self.write_log("Waiting for user action")

    # ========================================
    # Main toolbar
    # ========================================

    def create_toolbar(self):

        toolbar = QToolBar("主要工具列")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        actions = [
            ("新增任務", False),
            ("編輯任務", False),
            ("刪除任務", False),
            ("開始監測", False),
            ("暫停監測", False),
            ("停止監測", False),
            ("設定", False),
        ]

        for name, enabled in actions:
            action = QAction(name, self)
            action.setEnabled(enabled)
            toolbar.addAction(action)

    # ========================================
    # Main layout
    # ========================================

    def create_main_layout(self):

        central = QWidget()
        self.setCentralWidget(central)

        layout = QVBoxLayout(central)

        main_splitter = QSplitter(Qt.Orientation.Vertical)

        content_splitter = QSplitter(
            Qt.Orientation.Horizontal
        )

        content_splitter.addWidget(
            self.create_task_panel()
        )

        content_splitter.addWidget(
            self.create_browser_panel()
        )

        content_splitter.setSizes([350, 1150])
        content_splitter.setStretchFactor(0, 0)
        content_splitter.setStretchFactor(1, 1)
        content_splitter.setChildrenCollapsible(False)

        main_splitter.addWidget(content_splitter)
        main_splitter.addWidget(self.create_log_panel())

        main_splitter.setSizes([750, 150])
        main_splitter.setStretchFactor(0, 1)
        main_splitter.setStretchFactor(1, 0)
        main_splitter.setChildrenCollapsible(False)

        layout.addWidget(main_splitter)

    # ========================================
    # Task management panel
    # ========================================

    def create_task_panel(self):

        panel = QWidget()
        panel.setMinimumWidth(240)

        layout = QVBoxLayout(panel)

        title = QLabel("購票任務")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        self.task_list = QListWidget()
        layout.addWidget(self.task_list)

        self.task_count = QLabel("任務數量：0")
        layout.addWidget(self.task_count)

        self.monitor_count = QLabel("監測中：0")
        layout.addWidget(self.monitor_count)

        return panel

    # ========================================
    # Embedded browser
    # ========================================

    def create_browser_panel(self):

        panel = QWidget()
        layout = QVBoxLayout(panel)

        title = QLabel("影城訂票瀏覽器")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)

        navigation = QHBoxLayout()

        self.browser = QWebEngineView()

        for name, url in CINEMAS.items():

            button = QPushButton(name)

            button.clicked.connect(
                lambda checked=False, u=url:
                self.open_website(u)
            )

            navigation.addWidget(button)

        back_button = QPushButton("上一頁")
        back_button.clicked.connect(self.browser.back)
        navigation.addWidget(back_button)

        forward_button = QPushButton("下一頁")
        forward_button.clicked.connect(self.browser.forward)
        navigation.addWidget(forward_button)

        reload_button = QPushButton("重新整理")
        reload_button.clicked.connect(self.browser.reload)
        navigation.addWidget(reload_button)

        external_button = QPushButton("外部瀏覽器")
        external_button.clicked.connect(self.open_external)
        navigation.addWidget(external_button)

        navigation.addStretch()

        layout.addLayout(navigation)

        self.address = QLineEdit()
        self.address.setPlaceholderText("輸入網站網址")

        self.address.returnPressed.connect(
            lambda: self.open_website(self.address.text())
        )

        layout.addWidget(self.address)

        self.browser_status = QLabel("等待開啟影城網站")
        layout.addWidget(self.browser_status)

        layout.addWidget(self.browser, 1)

        return panel

    # ========================================
    # Log panel
    # ========================================

    def create_log_panel(self):

        panel = QWidget()
        layout = QVBoxLayout(panel)

        header = QHBoxLayout()

        title = QLabel("執行紀錄")
        title.setObjectName("sectionTitle")
        header.addWidget(title)

        header.addStretch()

        clear_button = QPushButton("清除紀錄")
        clear_button.clicked.connect(self.clear_log)
        header.addWidget(clear_button)

        layout.addLayout(header)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1000)

        layout.addWidget(self.log)

        return panel

    # ========================================
    # Status bar
    # ========================================

    def create_status_bar(self):

        status_bar = QStatusBar()
        self.setStatusBar(status_bar)

        self.system_status = QLabel("系統狀態：待命中")
        status_bar.addWidget(self.system_status)

        status_bar.addPermanentWidget(
            QLabel(f"Windows v{VERSION}")
        )

    # ========================================
    # Browser events
    # ========================================

    def connect_browser_signals(self):

        self.browser.urlChanged.connect(self.update_url)

        self.browser.loadStarted.connect(
            self.load_started
        )

        self.browser.loadProgress.connect(
            self.load_progress
        )

        self.browser.loadFinished.connect(
            self.load_finished
        )

    def open_website(self, url):

        target = QUrl.fromUserInput(url)

        if target.scheme() not in ("http", "https"):
            self.write_log("Unsupported URL scheme")
            return

        if not target.isValid() or not target.host():
            self.write_log("Invalid website URL")
            return

        self.write_log(
            f"Opening: {self.safe_url(target)}"
        )

        self.browser.setUrl(target)

    def update_url(self, url):

        self.address.setText(url.toString())

    def load_started(self):

        self.browser_status.setText("網頁載入中...")
        self.system_status.setText("系統狀態：網頁載入中")

        self.write_log("Page loading started")

    def load_progress(self, progress):

        self.browser_status.setText(
            f"網頁載入中：{progress}%"
        )

    def load_finished(self, success):

        url = self.safe_url(self.browser.url())

        if success:

            self.browser_status.setText(
                "網頁載入完成，請確認內容"
            )

            self.system_status.setText(
                "系統狀態：待命中"
            )

            self.write_log(f"LOAD OK: {url}")

        else:

            self.browser_status.setText(
                "網頁載入失敗"
            )

            self.system_status.setText(
                "系統狀態：網頁載入異常"
            )

            self.write_log(f"LOAD FAILED: {url}")

    def open_external(self):

        url = self.browser.url()

        if url.scheme() in ("http", "https"):

            if QDesktopServices.openUrl(url):
                self.write_log(
                    "Opened in external browser"
                )
            else:
                self.write_log(
                    "Failed to open external browser"
                )

        else:
            self.write_log(
                "Please open a cinema website first"
            )

    # ========================================
    # Logging
    # ========================================

    @staticmethod
    def safe_url(url):

        return url.toString(
            QUrl.UrlFormattingOption.RemoveUserInfo
            | QUrl.UrlFormattingOption.RemoveQuery
            | QUrl.UrlFormattingOption.RemoveFragment
    )

    def write_log(self, message):

        timestamp = datetime.now().strftime("%H:%M:%S")

        self.log.appendPlainText(
            f"[{timestamp}] {message}"
        )

    def clear_log(self):

        self.log.clear()
        self.write_log("Log cleared")

    # ========================================
    # Application styles
    # ========================================

    def apply_styles(self):

        self.setStyleSheet("""
            QWidget {
                font-family: "Microsoft JhengHei UI";
                font-size: 13px;
            }

            QLabel#sectionTitle {
                font-size: 16px;
                font-weight: bold;
                padding: 5px;
            }

            QPushButton {
                padding: 6px 12px;
                min-height: 24px;
            }

            QToolBar {
                spacing: 6px;
                padding: 6px;
            }

            QLineEdit {
                padding: 5px;
            }

            QListWidget {
                border: 1px solid #cccccc;
                border-radius: 4px;
            }

            QPlainTextEdit {
                font-family: Consolas;
                font-size: 12px;
            }

            QSplitter::handle {
                background-color: #dddddd;
            }
        """)

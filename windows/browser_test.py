import sys
from datetime import datetime

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
	QApplication,
	QMainWindow,
	QWidget,
	QVBoxLayout,
	QHBoxLayout,
	QPushButton,
	QLineEdit,
	QLabel,
	QPlainTextEdit,
)
from PySide6.QtWebEngineWidgets import QWebEngineView


VERSION = "0.1.0"

CINEMAS = {
	"威秀影城": "https://www.vscinemas.com.tw/",
	"秀泰影城": "https://www.showtimes.com.tw/",
}


class BrowserTest(QMainWindow):
	def __init__(self):
		super().__init__()

		self.setWindowTitle(f"Cinema Ticket Assistant - Browser Test v{VERSION}")
		self.resize(1280, 900)

		central = QWidget()
		self.setCentralWidget(central)

		layout = QVBoxLayout(central)
		toolbar = QHBoxLayout()
		self.browser = QWebEngineView()

		for name, url in CINEMAS.items():
			button = QPushButton(name)
			button.clicked.connect(
				lambda checked=False, u=url: self.open_website(u)
			)
			toolbar.addWidget(button)

		back_button = QPushButton("上一頁")
		back_button.clicked.connect(self.browser.back)
		toolbar.addWidget(back_button)

		reload_button = QPushButton("重新整理")
		reload_button.clicked.connect(self.browser.reload)
		toolbar.addWidget(reload_button)

		external_button = QPushButton("使用外部瀏覽器")
		external_button.clicked.connect(self.open_external)
		toolbar.addWidget(external_button)
		toolbar.addStretch()
		layout.addLayout(toolbar)

		self.address = QLineEdit()
		self.address.setPlaceholderText("輸入網站網址")
		self.address.returnPressed.connect(
			lambda: self.open_website(self.address.text())
		)
		layout.addWidget(self.address)

		self.status_label = QLabel("等待開啟影城網站")
		layout.addWidget(self.status_label)
		layout.addWidget(self.browser, 1)

		self.log = QPlainTextEdit()
		self.log.setReadOnly(True)
		self.log.setMaximumHeight(130)
		self.log.setMaximumBlockCount(500)
		layout.addWidget(self.log)

		self.browser.urlChanged.connect(self.update_url)
		self.browser.loadStarted.connect(self.load_started)
		self.browser.loadFinished.connect(self.load_finished)
		self.browser.loadProgress.connect(self.load_progress)

		self.write_log("Browser test initialized")

	def write_log(self, message):
		timestamp = datetime.now().strftime("%H:%M:%S")
		self.log.appendPlainText(f"[{timestamp}] {message}")

	def open_website(self, url):
		self.write_log(f"Opening: {url}")
		self.browser.setUrl(QUrl.fromUserInput(url))

	def update_url(self, url):
		self.address.setText(url.toString())

	def load_started(self):
		self.status_label.setText("網頁載入中...")
		self.write_log("Page loading started")

	def load_progress(self, progress):
		self.status_label.setText(f"網頁載入中：{progress}%")

	def load_finished(self, success):
		if success:
			self.status_label.setText("網頁載入完成，請確認內容")
			self.write_log(f"LOAD OK: {self.browser.url().toString()}")
		else:
			self.status_label.setText("網頁載入失敗")
			self.write_log(f"LOAD FAILED: {self.browser.url().toString()}")

	def open_external(self):
		url = self.browser.url()

		if url.scheme() in ("http", "https"):
			QDesktopServices.openUrl(url)
			self.write_log("Opened in external browser")
		else:
			self.write_log("Please open a cinema website first")


if __name__ == "__main__":
	app = QApplication(sys.argv)
	window = BrowserTest()
	window.show()
	sys.exit(app.exec())

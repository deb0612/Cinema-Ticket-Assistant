
import re
from datetime import datetime

from PySide6.QtCore import Qt, QUrl, QTimer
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
    QListWidgetItem,
    QPlainTextEdit,
    QSplitter,
    QToolBar,
    QStatusBar,
    QMessageBox,
    QDialog,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

from windows.storage.database import TaskDatabase
from windows.core.task_model import TaskStatus
from windows.ui.task_dialog import TaskDialog
from windows.browser.live_capture import LiveCaptureEngine
from windows.browser.page_detector import PageDetector
from windows.browser.capture_diagnostics import CaptureDiagnosticAnalyzer
from windows.browser.session_metadata_probe import SessionMetadataProbe
from windows.core.capture_model import CaptureRequest, CaptureStatus
from windows.ui.booking_handoff_controller import (
    install_booking_handoff, refresh_booking_handoff,
)


VERSION = "0.1.0"
BROWSER_MODE_VERSION = "1.0.0"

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
        self.capture_engine = LiveCaptureEngine(self.browser, self)
        from windows.browser.session_selection_tracker import SessionSelectionTracker
        self._session_selection_tracker = SessionSelectionTracker()
        from windows.ui.seat_monitor_controller import SeatMonitorController
        self._seat_monitor_controller = SeatMonitorController()
        self._seat_monitor_timer = QTimer(self)
        self._seat_monitor_timer.setInterval(1000)
        self._seat_monitor_timer.timeout.connect(self._seat_monitor_tick)
        self._session_loaded_navigation_id = None
        self._capture_closing = False
        self._capture_request_id = None
        self.capture_engine.capture_finished.connect(
            self.on_capture_finished
        )
        self.connect_browser_signals()
        self.apply_styles()

        self.write_log("Cinema Ticket Assistant initialized")
        self.write_log(f"Windows version: {VERSION}")
        self.database = None

        self.create_task_details_panel()

        self.task_list.currentItemChanged.connect(
            self.update_task_actions
        )

        self.task_list.currentItemChanged.connect(
            self.update_task_details
        )
        self.task_list.currentItemChanged.connect(
            self._on_session_task_changed
        )

        self.task_list.itemDoubleClicked.connect(
            lambda item: self.edit_task()
        )

        if self.initialize_database():
            if self.refresh_task_list():
                self.toolbar_actions["新增任務"].setEnabled(True)

        self.update_task_actions()
        self.update_task_details()

        self.write_log("Waiting for user action")

        # Local sale-time reminders only. No automatic browser or booking action.
        from windows.ui.sale_reminder_controller import SaleReminderController
        self._sale_reminder_controller = SaleReminderController(self)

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
            ("從場次新增任務", True),
            ("預約開賣", True),
            ("連結預約場次", True),
            ("測試開賣提醒", True),
            ("開賣準備", True),
            ("公開座位監測", True),
            ("設定", False),
        ]

        self.toolbar_actions = {}

        for name, enabled in actions:
            action = QAction(name, self)
            action.setEnabled(enabled)
            toolbar.addAction(action)
            self.toolbar_actions[name] = action

        self.toolbar_actions["新增任務"].triggered.connect(
            self.add_task
        )

        self.toolbar_actions["編輯任務"].triggered.connect(
            self.edit_task
        )

        self.toolbar_actions["刪除任務"].triggered.connect(
            self.delete_task
        )
        self.toolbar_actions["開始監測"].triggered.connect(self.start_seat_monitor)
        self.toolbar_actions["暫停監測"].triggered.connect(self.pause_seat_monitor)
        self.toolbar_actions["停止監測"].triggered.connect(self.stop_seat_monitor)
        self.toolbar_actions["公開座位監測"].triggered.connect(self.open_public_preview_monitor)
        self.toolbar_actions["從場次新增任務"].triggered.connect(self.open_public_preview_import)
        self.toolbar_actions["預約開賣"].triggered.connect(self.add_presale_task)
        self.toolbar_actions["連結預約場次"].triggered.connect(self.open_presale_screening)
        self.toolbar_actions["測試開賣提醒"].triggered.connect(self.test_sale_reminder)
        from windows.ui.sale_preparation_dialog import open_sale_preparation
        self.toolbar_actions["開賣準備"].triggered.connect(lambda: open_sale_preparation(self))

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
        self.task_list.setStyleSheet(
            "QListWidget { "
            "border: 1px solid #cccccc; "
            "border-radius: 4px; "
            "}"
        )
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
        self.browser.setAttribute(
            Qt.WidgetAttribute.WA_DeleteOnClose, False
        )

        self._browser_mode = "EMBEDDED"
        self._browser_layout = layout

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

        self.capture_button = QPushButton("擷取頁面")
        self.capture_button.setEnabled(False)
        self.capture_button.setToolTip("唯讀擷取目前選位頁面，不會購票")
        self.capture_button.clicked.connect(self.capture_current_page)
        navigation.addWidget(self.capture_button)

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

        self.capture_status = QLabel("擷取狀態：待命")
        layout.addWidget(self.capture_status)

        self.diagnostic_status = QLabel(
            "診斷結果：尚未擷取"
        )
        self.diagnostic_status.setTextFormat(
            Qt.TextFormat.PlainText
        )
        self.diagnostic_status.setWordWrap(True)
        layout.addWidget(self.diagnostic_status)

        mode_controls = QHBoxLayout()

        self.browser_mode_label = QLabel(
            "Browser Mode: EMBEDDED"
        )
        mode_controls.addWidget(self.browser_mode_label)

        self.browser_mode_button = QPushButton(
            "Detach Browser"
        )
        self.browser_mode_button.clicked.connect(
            self.toggle_browser_mode
        )
        mode_controls.addWidget(self.browser_mode_button)

        self.show_browser_button = QPushButton(
            "Show Browser"
        )
        self.show_browser_button.clicked.connect(
            self.show_browser_window
        )
        self.show_browser_button.setEnabled(False)
        mode_controls.addWidget(self.show_browser_button)

        mode_controls.addStretch()
        layout.addLayout(mode_controls)

        self.browser_placeholder = QLabel(
            "Detached browser is active. "
            "Use Show Browser to reopen its window."
        )
        self.browser_placeholder.setWordWrap(True)
        self.browser_placeholder.hide()

        layout.addWidget(self.browser_placeholder, 1)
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

        self.browser.loadStarted.connect(self.update_capture_action)
        self.browser.loadFinished.connect(self.update_capture_action)
        self.browser.urlChanged.connect(self.update_capture_action)

        self.browser.loadStarted.connect(
            self.invalidate_capture_diagnostics
        )
        self.browser.urlChanged.connect(
            self.invalidate_capture_diagnostics
        )

        # Connect after LiveCaptureEngine, so its navigation ID is current.
        self.browser.loadStarted.connect(self._on_session_load_started)
        self.browser.urlChanged.connect(self._on_session_url_changed)
        self.browser.loadFinished.connect(self._on_session_load_finished)
        self.browser.destroyed.connect(self._on_session_browser_destroyed)

    def _on_session_load_started(self):
        if getattr(self, "_seat_monitor_controller", None) is not None:
            self._monitor_abort("NAVIGATION_CHANGED")
        self._session_loaded_navigation_id = None

    def _on_session_url_changed(self, url):
        if getattr(self, "_seat_monitor_controller", None) is not None:
            self._monitor_abort("NAVIGATION_CHANGED")
        self._session_loaded_navigation_id = None
        tracker = self._session_selection_tracker
        if self._capture_closing:
            tracker.clear("WINDOW_CLOSING")
            return
        try:
            from windows.browser.session_selection_tracker import parse_entry_identifiers

            page_url = url.toString()
            navigation_id = self.capture_engine.navigation_id
            had_binding = tracker.has_binding
            if had_binding:
                # Never silently replace an active binding with new IDs.
                status = tracker.note_page(page_url, navigation_id)
            elif parse_entry_identifiers(page_url) is not None:
                task_id = self.selected_task_id()
                task = (
                    self.database.get_task(task_id)
                    if self.database is not None and task_id is not None
                    else None
                )
                status = tracker.record_entry(task, page_url, navigation_id)
            else:
                return
            self.write_log("Session entry event: " + status)
        except Exception:
            tracker.clear("INVALID_EVENT_CONTEXT")
            self.write_log("Session entry event: INVALID_EVENT_CONTEXT")

    def _on_session_load_finished(self, success):
        self._session_loaded_navigation_id = None
        tracker = self._session_selection_tracker
        if self._capture_closing:
            tracker.clear("WINDOW_CLOSING")
            return
        if not tracker.has_binding:
            return
        try:
            engine = self.capture_engine
            # Only a successful load on the actual browser can confirm a page.
            if success is not True or not engine.is_page_loaded:
                status = tracker.clear("LOAD_FAILED")
            else:
                status = tracker.note_page(
                    self.browser.url().toString(), engine.navigation_id,
                    success=True,
                )
                if status == "SEAT_PAGE_BOUND":
                    self._session_loaded_navigation_id = engine.navigation_id
            self.write_log("Session load event: " + status)
        except Exception:
            tracker.clear("INVALID_EVENT_CONTEXT")
            self.write_log("Session load event: INVALID_EVENT_CONTEXT")
        if getattr(self, "_seat_monitor_controller", None) is not None:
            self.update_capture_action()

    def _on_session_task_changed(self, *args):
        if getattr(self, "_seat_monitor_controller", None) is not None:
            self._monitor_abort("TASK_CHANGED")
        self._session_loaded_navigation_id = None
        tracker = self._session_selection_tracker
        if tracker.has_binding:
            tracker.clear("TASK_CHANGED")
            if not self._capture_closing:
                self.invalidate_capture_diagnostics()
                self.write_log("Session binding cleared: TASK_CHANGED")
        if getattr(self, "_seat_monitor_controller", None) is not None:
            self.update_capture_action()

    def _on_session_browser_destroyed(self, *args):
        if getattr(self, "_seat_monitor_controller", None) is not None:
            self._monitor_abort("BROWSER_DESTROYED")
        self._session_loaded_navigation_id = None
        self._session_selection_tracker.clear("BROWSER_DESTROYED")

    def _public_monitor_open(self):
        return getattr(self, "_public_preview_window", None) is not None

    def _public_preview_closed(self, *args):
        self._public_preview_window = None
        if not self._capture_closing:
            self._monitor_update_actions()

    def open_public_preview_import(self, *args):
        if self._capture_closing:
            return
        if self._public_monitor_open():
            self._public_preview_window.showNormal()
            self._public_preview_window.raise_()
            self._public_preview_window.activateWindow()
            return
        controller = self._seat_monitor_controller
        if (self.database is None or controller.active or controller.paused
                or self.capture_engine.is_busy):
            self.write_log("Public preview import: database required; stop existing monitor first")
            return

        from windows.browser.vieshow_public_seat_preview import TAIPEI
        from windows.core.public_preview_monitor import (
            draft_from_preview, imported_task_policy, task_fingerprint,
        )
        from windows.storage.public_preview_binding import (
            SavedPreviewBinding, PreviewBindingStore,
        )
        from dataclasses import replace
        from windows.ui.public_preview_monitor import PublicPreviewLauncher
        binding = {}

        def context_ok():
            if (self._capture_closing or self.database is None
                    or controller.active or controller.paused):
                return False
            if not binding:
                return True
            current = self.database.get_task(binding["id"])
            return (self.selected_task_id() == binding["id"] and current is not None
                    and task_fingerprint(current) == binding["fingerprint"])

        def import_task(snapshot, parent, still_valid):
            if not still_valid():
                return None
            try:
                seed = draft_from_preview(snapshot, now=datetime.now(TAIPEI))
            except ValueError:
                QMessageBox.warning(parent, "場次已大久未更新",
                                    "請關閉預覽並重新開啟該場次。")
                return None
            draft_id = seed.task_id
            dialog = TaskDialog(task=seed, parent=parent)
            dialog.setWindowTitle("確認官網場次與設定票券")
            if dialog.exec() != QDialog.DialogCode.Accepted:
                self.write_log("Public preview import: CANCELLED")
                return None
            try:
                if not still_valid():
                    raise ValueError("Context changed")
                task = dialog.get_task()
                policy = imported_task_policy(
                    task, snapshot, draft_id=draft_id, now=datetime.now(TAIPEI)
                )
                if self.database.get_task(draft_id) is not None:
                    raise ValueError("Task ID already exists")
                self.database.save_task(task)
            except Exception:
                self.write_log("Public preview import: REJECTED")
                QMessageBox.warning(parent, "任務未建立",
                                    "請保留官網自動填入的場次四個欄位，並確認資料仍在有效期內。")
                return None

            self.write_log("Public preview import: TASK_SAVED")
            try:
                refreshed = self.refresh_task_list()
                if refreshed:
                    self.select_task_by_id(draft_id)
                current = self.database.get_task(draft_id)
                if not refreshed or self.selected_task_id() != draft_id or current is None:
                    raise ValueError("Saved task cannot be bound")
                policy = imported_task_policy(
                    current, snapshot, draft_id=draft_id, now=datetime.now(TAIPEI)
                )
                binding.update(id=draft_id, fingerprint=task_fingerprint(current))
                # The current preview was independently validated by the
                # import callback. Preserve the exact hall and session.
                policy = replace(policy, expected_identity=snapshot.identity)
                try:
                    saved = SavedPreviewBinding.from_snapshot(
                        current, snapshot, now=datetime.now(TAIPEI),
                        source_url=getattr(parent, "source_url", ""))
                    policy = saved.policy_for(current, now=datetime.now(TAIPEI))
                    PreviewBindingStore(self.database.db_path).save(saved)
                    self.write_log("Public preview binding: SAVED")
                    refresh_booking_handoff(self)
                except Exception:
                    # Do not undo a successfully saved task if sidecar I/O fails.
                    self.write_log("Public preview binding: SAVE_FAILED; reopen via catalog")
                return policy
            except Exception:
                self.write_log("Public preview import: TASK_SAVED_REOPEN_REQUIRED")
                binding.update(id=draft_id, fingerprint="")
                QMessageBox.information(parent, "任務已儲存",
                                        "請重新選取新任務開啟公開座位監測。")
                return None

        try:
            window = PublicPreviewLauncher(
                None, context_ok, self.write_log, self, import_task=import_task
            )
            self._public_preview_window = window
            window.destroyed.connect(self._public_preview_closed)
            window.show()
            self._monitor_update_actions()
            self.write_log("Public preview import launcher: OPEN")
        except Exception:
            window = getattr(self, "_public_preview_window", None)
            if window is not None:
                window.close()
            self.write_log("Public preview import launcher: FAILED")

    def open_presale_screening(self, *args):
        """Convert the selected pre-sale plan only after explicit public selection."""
        if self._capture_closing:
            return
        if self._public_monitor_open():
            self._public_preview_window.showNormal()
            self._public_preview_window.raise_()
            self._public_preview_window.activateWindow()
            QMessageBox.information(self, "已有公開預覽視窗",
                                    "請先關閉目前的場次選擇／監測視窗。")
            return
        controller = self._seat_monitor_controller
        database = self.database
        if (database is None or controller.active or controller.paused
                or self.capture_engine.is_busy):
            QMessageBox.information(self, "無法連結預約",
                                    "請確認資料庫已連接，並先停止目前監測。")
            return

        from windows.browser.vieshow_public_seat_preview import TAIPEI
        from windows.core.presale_screening import (
            validate_presale_plan, prepare_presale_screening, confirmation_text,
        )
        from windows.core.public_preview_monitor import task_fingerprint
        from windows.storage.presale_screening_link import save_presale_screening
        from windows.ui.public_preview_monitor import PublicPreviewLauncher

        try:
            task_id = self.selected_task_id()
            plan = database.get_task(task_id) if task_id is not None else None
            validate_presale_plan(plan)
            state = {"fingerprint": task_fingerprint(plan)}
        except Exception:
            self.write_log("Presale screening: INVALID_OR_UNSUPPORTED_TASK")
            QMessageBox.information(self, "請選擇威秀預約開賣任務",
                                    "目前只有威秀公開座位預覽支援場次連結；"
                                    "秀泰預約仍可使用開賣提醒。")
            return

        def context_ok():
            try:
                if (self._capture_closing or self.database is not database
                        or controller.active or controller.paused
                        or self.capture_engine.is_busy
                        or self.selected_task_id() != task_id):
                    return False
                current = database.get_task(task_id)
                return (current is not None and state["fingerprint"]
                        and task_fingerprint(current) == state["fingerprint"])
            except Exception:
                return False

        def import_task(snapshot, parent, still_valid):
            if not still_valid() or not context_ok():
                return None
            try:
                candidate = prepare_presale_screening(plan, snapshot, now=datetime.now(TAIPEI))
            except (TypeError, ValueError):
                QMessageBox.warning(parent, "場次無法連結",
                                    "場次已過期或資料不完整，請重新開啟公開預覽。")
                return None
            if not self._confirm_presale_screening(parent, confirmation_text(
                    plan, candidate, snapshot.identity)):
                self.write_log("Presale screening: CANCELLED")
                return None
            try:
                if not still_valid() or not context_ok():
                    raise ValueError("Context changed")
                linked, policy = save_presale_screening(
                    database, plan, snapshot, source_url=getattr(parent, "source_url", ""))
            except Exception:
                self.write_log("Presale screening: REJECTED_OR_SAVE_FAILED")
                QMessageBox.warning(parent, "未完成場次連結",
                                    "原預約未轉換。請重新確認任務及場次後再試。")
                return None

            self.write_log("Presale screening: LINKED_AND_BINDING_SAVED")
            try:
                state["fingerprint"] = task_fingerprint(linked)
                refreshed = self.refresh_task_list()
                if refreshed:
                    self.select_task_by_id(task_id)
                if not refreshed or not context_ok() or not still_valid():
                    raise ValueError("Reopen required")
                return policy
            except Exception:
                state["fingerprint"] = ""
                self.write_log("Presale screening: LINKED_REOPEN_REQUIRED")
                QMessageBox.information(parent, "場次已連結",
                                        "原任務已更新，請重新選取任務並開啟公開座位監測。")
                return None

        try:
            window = PublicPreviewLauncher(
                None, context_ok, self.write_log, self, import_task=import_task,
                import_label="連結至此預約任務", title="威秀公開座位監測：連結預約場次",
                selection_hint="已選取預約任務：" + plan.task_name,
            )
            self._public_preview_window = window
            window.destroyed.connect(self._public_preview_closed)
            window.show()
            self._monitor_update_actions()
            self.write_log("Presale screening launcher: OPEN")
        except Exception:
            window = getattr(self, "_public_preview_window", None)
            if window is not None:
                window.close()
            self.write_log("Presale screening launcher: FAILED")
            QMessageBox.warning(self, "無法開啟場次選擇", "請確認程式及瀏覽器狀態。")

    def _confirm_presale_screening(self, parent, message):
        dialog = QMessageBox(parent)
        dialog.setWindowTitle("確認連結預約場次")
        dialog.setIcon(QMessageBox.Icon.Question)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(message)
        dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        dialog.setDefaultButton(QMessageBox.StandardButton.No)
        dialog.button(QMessageBox.StandardButton.Yes).setText("確認連結")
        dialog.button(QMessageBox.StandardButton.No).setText("取消")
        return dialog.exec() == QMessageBox.StandardButton.Yes

    def open_public_preview_monitor(self, *args):
        if self._capture_closing:
            return
        if self._public_monitor_open():
            self._public_preview_window.showNormal()
            self._public_preview_window.raise_()
            self._public_preview_window.activateWindow()
            self._public_preview_window.show_current_preview()
            return
        controller = self._seat_monitor_controller
        if controller.active or controller.paused or self.capture_engine.is_busy:
            self.write_log("Public preview: stop existing monitor first")
            return
        try:
            from windows.core.public_preview_monitor import PreviewPolicy, task_fingerprint
            from windows.browser.vieshow_public_seat_preview import TAIPEI
            from windows.storage.public_preview_binding import (
                SavedPreviewBinding, PreviewBindingStore,
            )
            from windows.ui.public_preview_monitor import PublicPreviewLauncher
            task_id = self.selected_task_id()
            task = self.database.get_task(task_id) if task_id is not None else None
            if task is None:
                raise ValueError("Missing task")
            if task.status == TaskStatus.PRESALE.value:
                self.open_presale_screening()
                return
            policy = PreviewPolicy.from_task(task)
            fingerprint = task_fingerprint(task)
        except Exception:
            self.write_log("Public preview: select a complete VieShow task; interval 60-600 seconds")
            return

        store = None
        try:
            store = PreviewBindingStore(self.database.db_path)
            saved = store.load(task, now=datetime.now(TAIPEI))
            if saved is not None:
                policy = saved.policy_for(task, now=datetime.now(TAIPEI))
                self.write_log("Public preview binding: FOUND")
                self.write_log("Public preview film source: " +
                               ("FOUND" if policy.source_url else "LEGACY_SOURCE_REQUIRED"))
            else:
                self.write_log("Public preview binding: UNBOUND; select once and start")
        except Exception:
            self.write_log("Public preview binding: READ_FAILED; use catalog")

        def context_ok():
            if (self._capture_closing or self.database is None
                    or self.selected_task_id() != task_id
                    or controller.active or controller.paused):
                return False
            current = self.database.get_task(task_id)
            return current is not None and task_fingerprint(current) == fingerprint

        def remember_task(snapshot, source_url=""):
            if store is None or not context_ok():
                return None
            # Legacy source migration must preserve the exact existing hall
            # and session, not merely the same movie/date/time.
            if policy.expected_identity is not None and snapshot.identity != policy.expected_identity:
                return None
            try:
                current = self.database.get_task(task_id)
                saved = SavedPreviewBinding.from_snapshot(
                    current, snapshot, now=datetime.now(TAIPEI),
                    source_url=source_url)
                bound_policy = saved.policy_for(current, now=datetime.now(TAIPEI))
                store.save(saved)
                self.write_log("Public preview binding: SAVED")
                refresh_booking_handoff(self)
                return bound_policy
            except ValueError:
                self.write_log("Public preview binding: NOT_PRIMARY_OR_STALE")
            except Exception:
                self.write_log("Public preview binding: SAVE_FAILED")
            return None

        try:
            window = PublicPreviewLauncher(
                policy, context_ok, self.write_log, self,
                remember_task=remember_task if not policy.source_url else None
            )
            self._public_preview_window = window
            window.destroyed.connect(self._public_preview_closed)
            window.show()
            self._monitor_update_actions()
            self.write_log("Public preview launcher: OPEN")
        except Exception:
            window = getattr(self, "_public_preview_window", None)
            if window is not None:
                window.close()
            self.write_log("Public preview launcher: FAILED")

    def _monitor_current_context(self):
        try:
            engine = self.capture_engine
            if (self._capture_closing or not engine.is_page_loaded
                    or self._session_loaded_navigation_id != engine.navigation_id):
                return None, None
            task_id = self.selected_task_id()
            task = self.database.get_task(task_id) if task_id is not None and self.database is not None else None
            if task is not None and getattr(task, "status", None) == TaskStatus.PRESALE.value:
                return None, None
            context = self._session_selection_tracker.monitor_context(
                task, engine.navigation_id
            )
            return task, context
        except Exception:
            return None, None

    def _monitor_update_actions(self):
        c = self._seat_monitor_controller
        try:
            engine = self.capture_engine
            tracker = self._session_selection_tracker
            ready = (
                not self._capture_closing and not c.active
                and getattr(self, "_public_preview_window", None) is None
                and not engine.is_busy and engine.is_page_loaded
                and tracker.has_binding
                and self._session_loaded_navigation_id == engine.navigation_id
                and getattr(self, "database", None) is not None
                and self.selected_task_id() is not None
            )
            if ready:
                _, context = self._monitor_current_context()
                ready = context is not None
            self.toolbar_actions["開始監測"].setEnabled(bool(ready))
            self.toolbar_actions["暫停監測"].setEnabled(c.active and not self._capture_closing)
            self.toolbar_actions["停止監測"].setEnabled((c.active or c.paused) and not self._capture_closing)
        except Exception:
            # A partially constructed or closing window must not enable monitoring.
            for key in ("開始監測", "暫停監測", "停止監測"):
                self.toolbar_actions[key].setEnabled(False)

    def _monitor_publish(self, update):
        c = self._seat_monitor_controller
        timer = self._seat_monitor_timer
        if self._capture_closing or not c.active:
            timer.stop()
        elif not timer.isActive():
            timer.start()
        if self._capture_closing:
            return
        if update is not None:
            self.write_log("Monitor event: " + update.event)
            self.write_log("Monitor state: " + update.state.value)
            if update.available is not None:
                self.write_log(f"Monitor available: {update.available}")
            if update.notify:
                self.write_log("Monitor count change/candidate (read-only; no booking)")
            if update.adjacency_unconfirmed:
                self.write_log("Monitor adjacency: UNCONFIRMED")
        self.monitor_count.setText(
            "監測中：" + str(int(c.active))
        )
        self.update_capture_action()

    def _monitor_cancel_owned(self, request_id):
        if request_id is not None and self._capture_request_id == request_id:
            self._capture_request_id = None
            self.capture_engine.cancel()
            if not self._capture_closing:
                self.capture_status.setText("擷取狀態：待命")
                self.diagnostic_status.setText("診斷結果：監測擷取已取消")

    def _monitor_abort(self, reason):
        c = getattr(self, "_seat_monitor_controller", None)
        if c is None or not c.active:
            return
        request_id = c.request_id
        update = c.stop(reason)
        self._monitor_cancel_owned(request_id)
        self._monitor_publish(update)

    def _monitor_dispatch(self):
        c = self._seat_monitor_controller
        if not c.awaiting_request:
            return
        try:
            started = self.capture_current_page(monitor_request=True)
        except Exception:
            started = False
        if not started and c.kind is not None:
            self._monitor_abort("CAPTURE_NOT_STARTED")

    def start_seat_monitor(self, *args):
        c = self._seat_monitor_controller
        if (self._capture_closing or c.active or self.capture_engine.is_busy
                or getattr(self, "_public_preview_window", None) is not None):
            return
        task, context = self._monitor_current_context()
        try:
            update = c.prepare(task, context)
        except (ValueError, TypeError):
            update = c.stop("INVALID_MONITOR_SETTINGS")
        self._monitor_publish(update)
        if c.awaiting_request:
            self._monitor_dispatch()

    def pause_seat_monitor(self, *args):
        c = self._seat_monitor_controller
        if not c.active:
            return
        request_id = c.request_id
        update = c.pause()
        self._monitor_cancel_owned(request_id)
        self._monitor_publish(update)

    def stop_seat_monitor(self, *args):
        c = self._seat_monitor_controller
        if not (c.active or c.paused):
            return
        request_id = c.request_id
        update = c.stop()
        self._monitor_cancel_owned(request_id)
        self._monitor_publish(update)

    def _seat_monitor_tick(self):
        c = self._seat_monitor_controller
        if self._capture_closing or not c.active:
            self._seat_monitor_timer.stop()
            return
        _, context = self._monitor_current_context()
        prior_request = c.request_id
        update = c.tick(context, busy=self.capture_engine.is_busy)
        if prior_request is not None and not c.owns(prior_request):
            self._monitor_cancel_owned(prior_request)
        if update is not None:
            self._monitor_publish(update)
            if update.event == "POLL_DUE":
                self._monitor_dispatch()

    def invalidate_capture_diagnostics(self, *args):
        if self._capture_closing:
            return

        self._capture_request_id = None

        self.capture_status.setText(
            "擷取狀態：待命"
        )

        self.diagnostic_status.setText(
            "診斷結果：頁面已變更，請重新擷取"
        )

        self.update_capture_action()

    def update_capture_action(self, *args):
        engine = self.capture_engine
        enabled = False
        if not self._capture_closing and not engine.is_busy and engine.is_page_loaded:
            try:
                detection = PageDetector.detect(engine._current_url())
                enabled = detection.is_seat_page_candidate
            except Exception:
                enabled = False
        c = getattr(self, "_seat_monitor_controller", None)
        if c is not None and c.active:
            enabled = False
        self.capture_button.setEnabled(enabled)
        if c is not None:
            self._monitor_update_actions()

    def capture_current_page(self, *args, monitor_request=False):
        c = getattr(self, "_seat_monitor_controller", None)
        if monitor_request:
            if c is None or not c.awaiting_request:
                return False
        elif c is not None and c.active:
            return False
        if self._capture_closing or self.capture_engine.is_busy:
            return False
        try:
            detection = PageDetector.detect(
                self.capture_engine._current_url()
            )
        except Exception:
            self.write_log("Capture: URL inspection failed")
            return False
        if not detection.is_seat_page_candidate:
            self.write_log("Capture: unsupported page")
            return False

        # Diagnostic only: not associated with a verified booking task.
        request = CaptureRequest(
            task_id="MANUAL-DIAGNOSTIC",
            expected_source=detection.source
        )
        if monitor_request and not c.attach(request.request_id):
            return False
        self._capture_request_id = request.request_id
        self.capture_button.setEnabled(False)
        self.capture_status.setText("擷取狀態：擷取中")
        self.diagnostic_status.setText(
            "診斷結果：分析等待中"
        )
        self.write_log("Capture requested (read-only diagnostic)")
        return self.capture_engine.capture(request)

    def on_capture_finished(self, result):
        if self._capture_closing:
            return
        if result.request_id != self._capture_request_id:
            return
        self._capture_request_id = None
        self.capture_status.setText(
            f"擷取狀態：{result.status.value}"
        )
        self.write_log(f"Capture status: {result.status.value}")
        monitor_observation = None
        if result.is_success:
            snapshot = result.snapshot
            self.write_log(f"Capture source: {snapshot.source.value}")
            self.write_log(f"Capture HTML length: {snapshot.html_length}")
            self.write_log("Session verification pending")
            self.capture_status.setText("擷取狀態：成功（場次未驗證）")
            monitor_observation = self.run_capture_diagnostics(result)

        else:
            self.diagnostic_status.setText(
                "診斷結果：擷取未成功"
            )

        c = getattr(self, "_seat_monitor_controller", None)
        if c is not None and c.owns(result.request_id):
            _, context = self._monitor_current_context()
            failure = None
            if not result.is_success:
                failure = "POLL_TIMEOUT" if result.status.value == "TIMEOUT" else "PAGE_CHANGED"
            try:
                update = c.finish(
                    result.request_id, monitor_observation, context, failure=failure
                )
            except Exception:
                update = c.stop("MONITOR_RESULT_ERROR")
            self._monitor_publish(update)
        # Do not retain or persist raw HTML in the GUI.
        self.update_capture_action()

    def run_capture_diagnostics(self, result):

        if self._capture_closing:
            return

        try:
            engine = self.capture_engine
            snapshot = result.snapshot
            navigation_id = engine.navigation_id

            if (
                not engine.is_page_loaded
                or snapshot.navigation_id != navigation_id
                or not snapshot.is_fresh()
            ):
                self.diagnostic_status.setText(
                    "診斷結果：頁面已變更或資料已過期"
                )
                self.write_log("Diagnostics rejected: stale page")
                return

            seat_report = CaptureDiagnosticAnalyzer.analyze(
                result,
                current_navigation_id=navigation_id,
            )

            metadata_report = SessionMetadataProbe.analyze(
                result,
                current_navigation_id=navigation_id,
            )


            evidence_report = None
            dom_report = None
            session_candidate_report = None

            if snapshot.source.value == "VIESHOW":

                from windows.browser.session_evidence_inspector import (
                    SessionEvidenceInspector,
                )

                evidence_report = SessionEvidenceInspector.analyze(
                    result,
                    current_navigation_id=navigation_id,
                )

                from windows.browser.session_dom_inspector import (
                    SessionDOMInspector,
                )

                dom_report = SessionDOMInspector.analyze(
                    result,
                    current_navigation_id=navigation_id,
                )

                from windows.browser.session_identity_extractor import (
                    SessionIdentityExtractor,
                )

                session_candidate_report = (
                    SessionIdentityExtractor.inspect_candidates(
                        result,
                        current_navigation_id=navigation_id,
                    )
                )

            # Snapshot-only task diagnostics. Expected IDs originate only
            # from independently observed browser entry events.
            session_text = "場次候選欄位：未啟用"
            task_match_status = "NOT_ENABLED"
            observation_status = "NOT_REQUESTED"
            task_session_status = "NOT_REQUESTED"
            comparison_status = "NOT_REQUESTED"
            comparison_requested = False
            session_verified = False
            tracker = getattr(self, "_session_selection_tracker", None)
            binding_status = tracker.status if tracker is not None else "NO_BINDING"

            if session_candidate_report is not None:
                session_text = (
                    f"場次候選欄位："
                    f"{len(session_candidate_report.detected_fields)}/7"
                    f" ({session_candidate_report.status})"
                )

                if session_candidate_report.status != "CANDIDATE_COMPLETE":
                    task_match_status = "CANDIDATES_UNAVAILABLE"
                else:
                    try:
                        database = getattr(self, "database", None)
                        get_selected_id = getattr(self, "selected_task_id", None)
                        task_id = (
                            get_selected_id()
                            if database is not None and callable(get_selected_id)
                            else None
                        )
                        task = (
                            database.get_task(task_id)
                            if task_id is not None
                            else None
                        )
                        if task is None:
                            task_match_status = "NO_TASK_SELECTED"
                        else:
                            from windows.browser.session_identity_bridge import (
                                inspect_task_session,
                            )

                            binding_report = None
                            if tracker is not None and tracker.has_binding:
                                if getattr(
                                    self, "_session_loaded_navigation_id", None
                                ) == navigation_id:
                                    comparison_requested = True
                                    binding_report = tracker.compare(
                                        result, task,
                                        current_navigation_id=navigation_id,
                                    )
                                    binding_status = binding_report.status
                                else:
                                    binding_status = "SEAT_LOAD_NOT_CONFIRMED"
                            if binding_report is not None and binding_report.task_report is not None:
                                task_report = binding_report.task_report
                            else:
                                task_report = inspect_task_session(
                                    result, task,
                                    current_navigation_id=navigation_id,
                                    expected=None,
                                )
                            if task_report.comparison is not None:
                                comparison_status = task_report.comparison.status.value
                            task_session_status = task_report.status
                            observation_status = task_report.observation.status
                            task_match_status = (
                                task_report.task_match.status.value
                                if task_report.task_match is not None
                                else "UNAVAILABLE"
                            )
                            session_verified = bool(
                                binding_report is not None
                                and binding_report.comparison_passed
                                and task_report.comparison_passed
                            )
                    except Exception:
                        session_verified = False
                        comparison_status = (
                            "ERROR" if comparison_requested else "NOT_REQUESTED"
                        )
                        task_match_status = "TASK_INSPECTION_ERROR"
                        observation_status = "ERROR"
                        task_session_status = "ERROR"

            task_labels = {
                "CANDIDATE_MATCH": "條件符合（未驗證）",
                "NO_TASK_SELECTED": "未選擇任務",
                "INCOMPLETE_TASK": "任務條件未填完",
                "SOURCE_MISMATCH": "影城品牌不符",
                "CINEMA_MISMATCH": "影城地點不符",
                "MOVIE_MISMATCH": "電影名稱不符",
                "DATE_MISMATCH": "觀影日期不符",
                "SHOWTIME_MISMATCH": "放映時間不符",
                "CANDIDATES_UNAVAILABLE": "場次候選資料不足",
                "NOT_ENABLED": "未啟用",
                "UNAVAILABLE": "場次觀測資料不可用",
                "TASK_INSPECTION_ERROR": "任務比對失敗",
            }
            task_text = (
                "任務比對（擷取當下）："
                + task_labels.get(task_match_status, task_match_status)
                + f" [{task_match_status}]"
            )
            if task_session_status != "NOT_REQUESTED":
                task_text += f" | {task_session_status}"

            if (
                self._capture_closing
                or not engine.is_page_loaded
                or engine.navigation_id != navigation_id
                or not snapshot.is_fresh()
            ):
                self.diagnostic_status.setText(
                    "診斷結果：頁面已變更或資料已過期"
                )
                self.write_log("Diagnostics discarded: stale page")
                return

            if session_candidate_report is not None:

                self.write_log(
                    "Session candidate status: "
                    + session_candidate_report.status
                )

                fields = (
                    ", ".join(
                        session_candidate_report.detected_fields
                    )
                    or "NONE"
                )

                self.write_log(
                    "Session candidate fields: " + fields
                )

                self.write_log(
                    "Session candidate verification: DISABLED"
                )

            self.write_log(
                f"Seat diagnostic status: {seat_report.status.value}"
            )

            if seat_report.is_success:

                self.write_log(
                    f"Total seats: {seat_report.total_seats}"
                )
                self.write_log(
                    f"Available seats: {seat_report.available_seats}"
                )
                self.write_log(
                    f"Occupied seats: {seat_report.occupied_seats}"
                )
                self.write_log(
                    f"Reserved seats: {seat_report.reserved_seats}"
                )
                self.write_log(
                    f"Selected seats: {seat_report.selected_seats}"
                )
                self.write_log(
                    f"Disabled seats: {seat_report.disabled_seats}"
                )
                self.write_log(
                    f"Unknown seats: {seat_report.unknown_seats}"
                )

                seat_text = (
                    f"總座位：{seat_report.total_seats} | "
                    f"可選：{seat_report.available_seats} | "
                    f"已占用：{seat_report.occupied_seats} | "
                    f"保留：{seat_report.reserved_seats} | "
                    f"已選：{seat_report.selected_seats} | "
                    f"停用：{seat_report.disabled_seats} | "
                    f"未知：{seat_report.unknown_seats}"
                )

            else:
                seat_text = (
                    f"座位解析：{seat_report.status.value}"
                )

            self.write_log(
                f"Metadata probe status: {metadata_report.status.value}"
            )

            if metadata_report.is_success:

                self.write_log(
                    f"Metadata candidates: "
                    f"{metadata_report.candidate_count}"
                )

                categories = (
                    ", ".join(metadata_report.detected_categories)
                    or "NONE"
                )

                self.write_log(
                    f"Metadata categories: {categories}"
                )

                for candidate in metadata_report.candidates:
                    self.write_log(
                        f"Metadata field: {candidate.category}/"
                        f"{candidate.field_name} "
                        f"x{candidate.occurrence_count}"
                    )

                metadata_text = (
                    f"Metadata 線索："
                    f"{metadata_report.candidate_count}"
                )

            else:
                metadata_text = (
                    f"Metadata 解析：{metadata_report.status.value}"
                )

            if evidence_report is not None:

                self.write_log(
                    f"Evidence inspector status: "
                    f"{evidence_report.status.value}"
                )

                if evidence_report.is_success:

                    self.write_log(
                        f"Evidence candidates: "
                        f"{evidence_report.candidate_count}"
                    )

                    evidence_categories = (
                        ", ".join(
                            evidence_report.detected_categories
                        )
                        or "NONE"
                    )

                    self.write_log(
                        f"Evidence categories: "
                        f"{evidence_categories}"
                    )

                    self.write_log(
                        f"Evidence JSON blocks: "
                        f"{evidence_report.json_blocks}"
                    )

                    self.write_log(
                        f"Evidence skipped JSON blocks: "
                        f"{evidence_report.skipped_json_blocks}"
                    )

                    for item in evidence_report.candidates:

                        self.write_log(
                            f"Evidence field: "
                            f"{item.category}/{item.field_name} "
                            f"[{item.location.value}] "
                            f"element={item.element_type} "
                            f"x{item.occurrence_count}"
                        )

            else:

                self.write_log(
                    "Evidence inspector: NOT_ENABLED"
                )

            if dom_report is not None:

                self.write_log(
                    f"DOM inspector status: "
                    f"{dom_report.status.value}"
                )

                if dom_report.is_success:

                    self.write_log(
                        f"DOM candidates: "
                        f"{dom_report.candidate_count}"
                    )

                    dom_categories = ", ".join(
                        sorted({
                            item.category
                            for item in dom_report.candidates
                        })
                    ) or "NONE"

                    self.write_log(
                        f"DOM categories: {dom_categories}"
                    )

                    for item in dom_report.candidates:

                        element_id = (
                            item.element_id or "-"
                        )

                        classes = (
                            ".".join(item.element_classes)
                            or "-"
                        )

                        ancestors = (
                            " > ".join(item.ancestor_path)
                            or "-"
                        )

                        attribute = (
                            item.attribute_name or "-"
                        )

                        self.write_log(
                            f"DOM field: "
                            f"{item.category}/{item.field_name} "
                            f"tag={item.element_tag} "
                            f"id={element_id} "
                            f"class={classes} "
                            f"attribute={attribute} "
                            f"x{item.occurrence_count}"
                        )

                        self.write_log(
                            f"DOM path: {ancestors}"
                        )

            else:

                self.write_log(
                    "DOM inspector: NOT_ENABLED"
                )

            self.write_log("Task observation status: " + observation_status)
            self.write_log("Task match status: " + task_match_status)
            self.write_log("Task session status: " + task_session_status)
            if session_verified and (
                not tracker.has_binding
                or getattr(self, "_session_loaded_navigation_id", None) != navigation_id
                or self.selected_task_id() != task_id
                or not engine.is_page_loaded
                or engine.navigation_id != navigation_id
                or not snapshot.is_fresh()
            ):
                session_verified = False
                comparison_status = "DISCARDED"
                binding_status = "CONTEXT_CHANGED"
            self.write_log("Session binding status: " + binding_status)
            self.write_log("Session comparison status: " + comparison_status)
            if session_verified:
                self.write_log("Session verified: True")
                if hasattr(self, "capture_status"):
                    self.capture_status.setText("擷取狀態：成功（擷取當下場次已驗證）")
                task_text = task_text.replace(
                    "條件符合（未驗證）", "條件符合（已獨立比對）"
                )
            else:
                self.write_log("Session verified: False")
            self.write_log("Booking ready: False")

            self.diagnostic_status.setText(
                "診斷結果（擷取當下）："
                + seat_text
                + chr(10)
                + metadata_text
                + " | " + session_text
                + chr(10) + task_text
                + " | " + binding_status
                + (
                    " | 場次已驗證（擷取當下） | 不可自動購票"
                    if session_verified
                    else " | 場次未驗證 | 不可自動購票"
                )
            )

            c = getattr(self, "_seat_monitor_controller", None)
            if c is not None and c.owns(result.request_id) and session_verified:
                from windows.ui.seat_monitor_controller import seat_observation
                _, context = self._monitor_current_context()
                return seat_observation(
                    context, seat_report, session_verified=True, now=c.clock()
                )

        except Exception:
            self.diagnostic_status.setText(
                "診斷結果：分析失敗"
            )
            self.write_log("Diagnostic analysis failed")

    # ========================================
    # Browser mode management
    # ========================================

    @property
    def browser_mode(self):
        return self._browser_mode

    def toggle_browser_mode(self):
        target = (
            "EMBEDDED"
            if self._browser_mode == "DETACHED"
            else "DETACHED"
        )
        self.set_browser_mode(target)

    def set_browser_mode(self, mode):

        if mode not in ("EMBEDDED", "DETACHED"):
            raise ValueError("Unsupported browser mode")

        if self._capture_closing:
            return False

        if self.capture_engine.is_busy:
            self.write_log(
                "Browser mode switch blocked during capture"
            )
            return False

        if mode == self._browser_mode:
            if mode == "DETACHED":
                self.show_browser_window()
            return True

        if getattr(self, "_seat_monitor_controller", None) is not None:
            self._monitor_abort("BROWSER_MODE_CHANGED")
        tracker = getattr(self, "_session_selection_tracker", None)
        if tracker is not None:
            self._session_loaded_navigation_id = None
            if tracker.has_binding:
                tracker.clear("BROWSER_MODE_CHANGED")
                self.invalidate_capture_diagnostics()
                self.write_log("Session binding cleared: BROWSER_MODE_CHANGED")

        browser = self.browser
        browser.hide()

        if mode == "DETACHED":

            self._browser_layout.removeWidget(browser)

            browser.setParent(None)
            browser.setWindowFlags(Qt.WindowType.Window)

            browser.setWindowTitle(
                "Cinema Ticket Assistant - Browser"
            )
            browser.resize(1400, 900)

            self.browser_placeholder.show()

            self.browser_mode_button.setText(
                "Embed Browser"
            )
            self.show_browser_button.setEnabled(True)

        else:

            browser.setParent(
                self._browser_layout.parentWidget()
            )
            browser.setWindowFlags(Qt.WindowType.Widget)

            self._browser_layout.addWidget(browser, 1)

            self.browser_placeholder.hide()

            self.browser_mode_button.setText(
                "Detach Browser"
            )
            self.show_browser_button.setEnabled(False)

        self._browser_mode = mode

        self.browser_mode_label.setText(
            f"Browser Mode: {mode}"
        )

        browser.show()

        if mode == "DETACHED":
            browser.raise_()
            browser.activateWindow()

        self.write_log(f"Browser Mode: {mode}")

        return True

    def show_browser_window(self):

        if self._capture_closing:
            return

        self.browser.show()

        if self._browser_mode == "DETACHED":
            self.browser.raise_()
            self.browser.activateWindow()

    def closeEvent(self, event):
        self._capture_closing = True
        sale_dialog = getattr(self, "_sale_preparation_dialog", None)
        if sale_dialog is not None:
            sale_dialog.close()
        public_window = getattr(self, "_public_preview_window", None)
        if public_window is not None:
            public_window.close()
        if getattr(self, "_seat_monitor_controller", None) is not None:
            self._monitor_abort("WINDOW_CLOSING")
        self._capture_request_id = None
        tracker = getattr(self, "_session_selection_tracker", None)
        if tracker is not None:
            tracker.clear("WINDOW_CLOSING")
            self._session_loaded_navigation_id = None
        self.capture_button.setEnabled(False)
        self.capture_engine.cancel()
        super().closeEvent(event)
        if not event.isAccepted():
            self._capture_closing = False
            if tracker is not None:
                self.invalidate_capture_diagnostics()
            self.update_capture_action()
        elif self._browser_mode == "DETACHED":
            self.browser.close()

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

        if self._browser_mode == "DETACHED":
            self.show_browser_window()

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
        safe = QUrl(url)
        safe.setUserInfo(None)
        safe.setQuery(None)
        safe.setFragment(None)
        return safe.toString()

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

        """
        Apply styles only to explicit native GUI controls.

        Keep the MainWindow and WebEngine ancestry free
        of global stylesheets to avoid popup conflicts.
        """

        from PySide6.QtGui import QFont, QColor, QPalette
        from PySide6.QtWidgets import (
            QWidget,
            QLabel,
            QPushButton,
            QToolBar,
            QLineEdit,
            QPlainTextEdit,
            QSplitter,
            QSplitterHandle,
            QListWidget,
        )
        from PySide6.QtWebEngineWidgets import QWebEngineView

        self.setStyleSheet("")

        def contains_webengine(widget):

            return (
                isinstance(widget, QWebEngineView)
                or bool(widget.findChildren(QWebEngineView))
            )

        def inside_webengine(widget):

            parent = widget

            while parent is not None:

                if isinstance(parent, QWebEngineView):
                    return True

                parent = parent.parentWidget()

            return False

        def safe_native_control(widget):

            return (
                not contains_webengine(widget)
                and not inside_webengine(widget)
            )

        base_font = QFont("Microsoft JhengHei UI")
        base_font.setPixelSize(13)

        text_font = QFont("Consolas")
        text_font.setPixelSize(12)

        control_types = (
            QLabel,
            QPushButton,
            QToolBar,
            QLineEdit,
            QPlainTextEdit,
            QListWidget,
        )

        for widget in self.findChildren(QWidget):

            if not isinstance(widget, control_types):
                continue

            if not safe_native_control(widget):
                continue

            if isinstance(widget, QPlainTextEdit):
                widget.setFont(text_font)
            else:
                widget.setFont(base_font)

            if isinstance(widget, QLabel):

                if widget.objectName() == "sectionTitle":

                    widget.setStyleSheet(
                        "font-size: 16px; "
                        "font-weight: bold; "
                        "padding: 5px;"
                    )

            elif isinstance(widget, QPushButton):

                widget.setStyleSheet(
                    "padding: 6px 12px; "
                    "min-height: 24px;"
                )

            elif isinstance(widget, QToolBar):

                widget.setStyleSheet(
                    "QToolBar { "
                    "spacing: 6px; "
                    "padding: 6px; "
                    "}"
                )

            elif isinstance(widget, QLineEdit):

                widget.setStyleSheet(
                    "padding: 5px;"
                )

        for splitter in self.findChildren(QSplitter):

            if inside_webengine(splitter):
                continue

            for index in range(1, splitter.count()):

                handle = splitter.handle(index)

                if not isinstance(handle, QSplitterHandle):
                    continue

                if not safe_native_control(handle):
                    continue

                palette = handle.palette()

                palette.setColor(
                    QPalette.ColorRole.Window,
                    QColor("#dddddd")
                )

                handle.setPalette(palette)
                handle.setAutoFillBackground(True)

        # Preserve existing local QListWidget and
        # task detail title styles.
        #
        # Do not apply a stylesheet to MainWindow,
        # centralWidget, browser containers, or
        # QWebEngineView.

    # ========================================
    # SQLite database
    # ========================================

    def initialize_database(self):

        try:

            database = TaskDatabase()
            task_count = database.count_tasks()

        except Exception as exc:

            self.database = None

            self.system_status.setText(
                "系統狀態：資料庫連接失敗"
            )

            self.write_log(
                f"Database initialization failed: {exc}"
            )

            QMessageBox.critical(
                self,
                "資料庫錯誤",
                "無法開啟購票任務資料庫。\n"
                "任務管理功能暫時停用。\n\n"
                + str(exc)
            )

            return False

        self.database = database

        self.write_log(
            "SQLite database initialized"
        )

        self.write_log(
            f"Database path: {database.db_path}"
        )

        self.write_log(
            f"Stored tasks: {task_count}"
        )

        self.system_status.setText(
            "系統狀態：資料庫已連線"
        )

        return True

    # ========================================
    # Booking task list
    # ========================================

    def selected_task_id(self):

        item = self.task_list.currentItem()

        if item is None:
            return None

        return item.data(
            Qt.ItemDataRole.UserRole
        )

    def refresh_task_list(self):

        if self.database is None:
            return False

        selected_id = self.selected_task_id()

        try:

            tasks = self.database.get_all_tasks()

        except Exception as exc:

            self.write_log(
                f"Failed to load tasks: {exc}"
            )

            QMessageBox.warning(
                self,
                "任務讀取錯誤",
                "無法讀取購票任務。"
            )

            return False

        self.task_list.clear()

        monitoring_count = 0

        for task in tasks:

            text = (
                f"{task.task_name}\n"
                f"{task.cinema} | "
                f"{task.ticket_type} x {task.ticket_count}\n"
                f"優先程度：{task.priority} | "
                f"{task.status}"
            )

            item = QListWidgetItem(text)

            item.setData(
                Qt.ItemDataRole.UserRole,
                task.task_id
            )

            item.setToolTip(
                f"電影：{task.movie_name}\n"
                f"影城：{task.preferred_location}\n"
                f"日期：{task.movie_date}\n"
                f"場次：{task.preferred_showtime}"
            )

            self.task_list.addItem(item)

            if task.task_id == selected_id:
                self.task_list.setCurrentItem(item)

            if task.status == TaskStatus.MONITORING.value:
                monitoring_count += 1

        self.task_count.setText(
            f"任務數量：{len(tasks)}"
        )

        self.monitor_count.setText(
            f"監測中：{monitoring_count}"
        )

        self.update_task_details()

        self.write_log(
            f"Loaded {len(tasks)} booking tasks"
        )

        return True

    # ========================================
    # Add booking task
    # ========================================

    def select_task_by_id(self, task_id):

        for index in range(self.task_list.count()):

            item = self.task_list.item(index)

            if item.data(
                Qt.ItemDataRole.UserRole
            ) == task_id:

                self.task_list.setCurrentItem(item)

                return True

        return False

    def add_presale_task(self, *args):
        if self.database is None or self._capture_closing:
            return False
        from windows.ui.presale_dialog import PresaleDialog
        dialog = PresaleDialog(parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        task = dialog.get_task()
        try:
            self.database.save_task(task)
        except Exception:
            self.write_log("Presale task: SAVE_FAILED")
            QMessageBox.critical(self, "預約儲存錯誤", "無法儲存預約。")
            return False
        self.write_log(f"Presale task created: {task.task_id}")
        if self.refresh_task_list():
            self.select_task_by_id(task.task_id)
        else:
            QMessageBox.warning(self, "任務清單更新失敗", "預約已儲存，請重新開啟程式確認。")
        return True

    def test_sale_reminder(self, *args):
        self.write_log("Sale reminder test: BUTTON_CLICKED")
        try:
            if self._capture_closing:
                raise RuntimeError("Main window is closing")
            self._sale_reminder_controller.open_test_window()
        except Exception as exc:
            self.write_log(f"Sale reminder test: START_FAILED ({type(exc).__name__})")
            QMessageBox.warning(self, "測試開賣提醒",
                                f"無法啟動測試倒數（{type(exc).__name__}）。請查看執行紀錄。")

    def add_task(self):

        if self.database is None:
            return False

        dialog = TaskDialog(parent=self)

        if dialog.exec() != QDialog.DialogCode.Accepted:

            self.write_log(
                "Add task cancelled"
            )

            return False

        task = dialog.get_task()

        try:

            self.database.save_task(task)

        except Exception as exc:

            self.write_log(
                f"Failed to save task: {exc}"
            )

            QMessageBox.critical(
                self,
                "任務儲存錯誤",
                "無法儲存購票任務。"
            )

            return False

        self.write_log(
            f"Task created: {task.task_id}"
        )

        if self.refresh_task_list():

            self.select_task_by_id(
                task.task_id
            )

        else:

            QMessageBox.warning(
                self,
                "任務清單更新失敗",
                "任務已儲存，但清單更新失敗。"
                "請重新開啟程式確認。"
            )

        return True

    # ========================================
    # Edit booking task
    # ========================================

    def update_task_actions(self, *args):

        available = (
            self.database is not None
            and self.selected_task_id() is not None
        )

        self.toolbar_actions["編輯任務"].setEnabled(
            available
        )

        self.toolbar_actions["刪除任務"].setEnabled(
            available
        )
        if getattr(self, "_seat_monitor_controller", None) is not None:
            self._monitor_update_actions()

    def edit_task(self):

        if self.database is None:
            return False

        task_id = self.selected_task_id()

        if task_id is None:
            return False

        try:

            task = self.database.get_task(task_id)

        except Exception as exc:

            self.write_log(
                f"Failed to read task: {exc}"
            )

            QMessageBox.warning(
                self,
                "任務讀取錯誤",
                "無法讀取選取的購票任務。"
            )

            return False

        if task is None:

            QMessageBox.warning(
                self,
                "找不到任務",
                "選取的任務已不存在。"
            )

            self.refresh_task_list()

            return False

        if task.status == TaskStatus.PRESALE.value:
            from windows.ui.presale_dialog import PresaleDialog
            dialog = PresaleDialog(task=task, parent=self)
        else:
            dialog = TaskDialog(
                task=task,
                parent=self
            )

        if dialog.exec() != QDialog.DialogCode.Accepted:

            self.write_log(
                "Edit task cancelled"
            )

            return False

        updated_task = dialog.get_task()

        if updated_task.task_id != task_id:

            self.write_log(
                "Task identity mismatch"
            )

            QMessageBox.critical(
                self,
                "任務識別錯誤",
                "任務識別碼不一致，已取消儲存。"
            )

            return False

        try:

            self.database.save_task(
                updated_task
            )

        except Exception as exc:

            self.write_log(
                f"Failed to update task: {exc}"
            )

            QMessageBox.critical(
                self,
                "任務更新錯誤",
                "無法更新購票任務。"
            )

            return False

        self.write_log(
            f"Task updated: {task_id}"
        )

        if self.refresh_task_list():

            self.select_task_by_id(task_id)

        else:

            QMessageBox.warning(
                self,
                "任務清單更新失敗",
                "任務已儲存，但清單更新失敗。"
                "請重新開啟程式確認。"
            )

        return True

    # ========================================
    # Delete booking task
    # ========================================

    def delete_task(self):

        if self.database is None:
            return False

        task_id = self.selected_task_id()

        if task_id is None:
            return False

        try:

            task = self.database.get_task(task_id)

        except Exception as exc:

            self.write_log(
                f"Failed to read task: {exc}"
            )

            QMessageBox.warning(
                self,
                "任務讀取錯誤",
                "無法讀取選取的購票任務。"
            )

            return False

        if task is None:

            QMessageBox.warning(
                self,
                "找不到任務",
                "選取的任務已不存在。"
            )

            self.refresh_task_list()

            return False

        if task.status == TaskStatus.MONITORING.value:

            QMessageBox.warning(
                self,
                "無法刪除任務",
                "請先停止監測，再刪除任務。"
            )

            return False

        message = (
            "確定要刪除以下購票任務嗎？\n\n"
            f"任務名稱：{task.task_name}\n"
            f"影城品牌：{task.cinema}\n"
            f"票種：{task.ticket_type} x "
            f"{task.ticket_count}\n\n"
            "刪除後將無法復原。"
        )

        confirm = QMessageBox(self)

        confirm.setIcon(
            QMessageBox.Icon.Warning
        )

        confirm.setWindowTitle(
            "確認刪除任務"
        )

        confirm.setTextFormat(
            Qt.TextFormat.PlainText
        )

        confirm.setText(message)

        delete_button = confirm.addButton(
            "刪除",
            QMessageBox.ButtonRole.DestructiveRole
        )

        cancel_button = confirm.addButton(
            "取消",
            QMessageBox.ButtonRole.RejectRole
        )

        confirm.setDefaultButton(
            cancel_button
        )

        confirm.setEscapeButton(
            cancel_button
        )

        confirm.exec()

        if confirm.clickedButton() != delete_button:

            self.write_log(
                "Delete task cancelled"
            )

            return False

        try:

            deleted = self.database.delete_task(
                task_id
            )

        except Exception as exc:

            self.write_log(
                f"Failed to delete task: {exc}"
            )

            QMessageBox.critical(
                self,
                "任務刪除錯誤",
                "無法刪除購票任務。"
            )

            return False

        if not deleted:

            self.write_log(
                f"Task not found: {task_id}"
            )

            self.refresh_task_list()

            return False

        self.write_log(
            f"Task deleted: {task_id}"
        )

        if not self.refresh_task_list():

            QMessageBox.warning(
                self,
                "任務清單更新失敗",
                "任務已刪除，但清單更新失敗。"
                "請重新開啟程式確認。"
            )

        self.update_task_actions()

        return True

    # ========================================
    # Booking task details
    # ========================================

    def create_task_details_panel(self):

        panel = self.task_list.parentWidget()
        layout = panel.layout()

        if layout is None:
            raise RuntimeError(
                "Task panel layout not found"
            )

        self.booking_handoff_button = QPushButton("前往官網購票")
        self.booking_handoff_button.setEnabled(False)
        self.booking_handoff_status = QLabel()
        self.booking_handoff_status.setTextFormat(Qt.TextFormat.PlainText)
        self.booking_handoff_status.setWordWrap(True)
        layout.addWidget(self.booking_handoff_button)
        layout.addWidget(self.booking_handoff_status)
        install_booking_handoff(
            self, self.booking_handoff_button, self.booking_handoff_status,
            opener=lambda url: QDesktopServices.openUrl(QUrl(url)),
        )

        self.task_details_title = QLabel(
            "任務詳細資訊"
        )

        self.task_details_title.setStyleSheet(
            "font-weight: bold; font-size: 15px;"
        )

        self.task_details = QPlainTextEdit()

        self.task_details.setReadOnly(True)

        self.task_details.setMinimumHeight(150)
        self.task_details.setMaximumHeight(300)

        self.task_details.setPlaceholderText(
            "請選取購票任務"
        )

        layout.addWidget(
            self.task_details_title
        )

        layout.addWidget(
            self.task_details
        )

    def update_task_details(self, *args):

        refresh_booking_handoff(self)
        self.task_details.clear()

        if self.database is None:
            return

        task_id = self.selected_task_id()

        if task_id is None:
            return

        try:

            task = self.database.get_task(
                task_id
            )

        except Exception as exc:

            self.task_details.setPlainText(
                "無法讀取任務詳細資訊"
            )

            self.write_log(
                f"Failed to load task details: {exc}"
            )

            return

        if task is None:
            return

        monitor = task.monitoring

        def value(text):
            return text or "未指定"

        def yes_no(flag):
            return "是" if flag else "否"

        locations = ", ".join(
            task.alternative_locations
        )

        showtimes = ", ".join(
            task.alternative_showtimes
        )

        lines = [
            "【基本資訊】",
            f"任務名稱：{task.task_name}",
            f"電影名稱：{task.movie_name}",
            f"影城品牌：{task.cinema}",
            f"指定影城：{value(task.preferred_location)}",
            f"觀影日期：{value(task.movie_date)}",
            f"指定場次：{value(task.preferred_showtime)}",
            f"開賣時間：{value(task.sale_datetime)}",
            f"優先程度：{task.priority}",
            f"任務狀態：{task.status}",
            "",
            "【購票設定】",
            f"票種：{task.ticket_type}",
            f"購票張數：{task.ticket_count} 張",
            f"座位偏好：{task.seat_preference}",
            f"相鄰座位：{yes_no(monitor.require_adjacent_seats)}",
            "",
            "【候補與特典】",
            f"候補影城：{value(locations)}",
            f"候補場次：{value(showtimes)}",
            f"特典優先：{task.bonus_priority}",
            f"特典備註：{value(task.bonus_notes)}",
            "",
            "【監測設定】",
            f"啟用監測設定：{yes_no(monitor.enabled)}",
            f"監測間隔：{monitor.interval_seconds} 秒",
            f"監測期限：{monitor.duration_hours} 小時",
            f"聲音提醒：{yes_no(monitor.sound_enabled)}",
            f"桌面通知：{yes_no(monitor.notification_enabled)}",
            f"找到座位後停止：{yes_no(monitor.stop_on_match)}",
            f"頻率限制時暫停：{yes_no(monitor.pause_on_rate_limit)}",
            f"CAPTCHA 時暫停：{yes_no(monitor.pause_on_captcha)}",
            f"購票完成後停止：{yes_no(monitor.stop_after_purchase)}",
            "",
            "【其他資訊】",
            f"訂票網址：{'已設定' if task.booking_url else '未設定'}",
            f"備註：{value(task.notes)}",
            f"建立時間：{task.created_at}",
            f"更新時間：{task.updated_at}",
            f"Task ID：{task.task_id}"
        ]

        self.task_details.setPlainText(
            "\n".join(lines)
        )

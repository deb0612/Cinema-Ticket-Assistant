"""Independent read-only public preview browser and bounded timer."""
from dataclasses import replace
from datetime import datetime
import re
from time import monotonic

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QInputDialog, QPushButton,
    QVBoxLayout, QComboBox, QLineEdit,
)
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor,
    QWebEngineUrlRequestInfo,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

from windows.browser.vieshow_public_seat_preview import TAIPEI, parse_preview
from windows.core.public_preview_monitor import (
    PreviewMonitor, PreviewPolicy, RequestGate, draft_from_preview,
    PUBLIC_CATALOG_URL, PUBLIC_COMING_URL, catalog_page_allowed, catalog_popup_kind,
    saved_film_detail_url,
)


from windows.browser.vieshow_public_seat_layout import analyze_seat_layout
from windows.core.seat_preference_analyzer import (
    SeatPreference, ANY, EARLY_ROWS, MIDDLE_ROWS, LATE_ROWS,
    LEFT_COLUMNS, CENTER_COLUMNS, RIGHT_COLUMNS, PREFER, STRICT,
)
from windows.core.seat_alert_tracker import SeatAlertPolicy, SeatAlertTracker
from windows.ui.preview_booking_handoff import (
    PreviewBookingHandoff, clear_preview_handoff, sync_preview_handoff,
    accept_preview_handoff,
)


def task_seat_preference(label):
    # Only recognized task preferences are mapped. No silent widening.
    if label in ("有位就買", "不限座位"):
        return SeatPreference()
    if label == "前排優先":
        return SeatPreference(row_zone=EARLY_ROWS)
    if label == "中間區域優先":
        return SeatPreference(row_zone=MIDDLE_ROWS, column_zone=CENTER_COLUMNS)
    if label == "後排優先":
        return SeatPreference(row_zone=LATE_ROWS)
    raise ValueError("Unrecognized task seat preference")


def _combo(entries):
    widget = QComboBox()
    for label, value in entries:
        widget.addItem(label, value)
    return widget


class _Interceptor(QWebEngineUrlRequestInterceptor):
    def __init__(self, gate, parent):
        super().__init__(parent)
        self.gate = gate

    def interceptRequest(self, info):
        try:
            main = info.resourceType() == QWebEngineUrlRequestInfo.ResourceType.ResourceTypeMainFrame
            method = bytes(info.requestMethod()).decode("ascii")
            allowed = self.gate.allow(info.requestUrl().toString(), method, main)
        except Exception:
            self.gate.blocked = True
            self.gate.block_reason = self.gate.block_reason or "INTERCEPTOR_ERROR"
            allowed = False
        if not allowed:
            info.block(True)


class _View(QWebEngineView):
    def __init__(self, profile, gate, parent, popup=None):
        super().__init__(parent)
        self._popup = popup
        self._page = QWebEnginePage(profile, self)
        self._interceptor = _Interceptor(gate, self._page)
        self._page.setUrlRequestInterceptor(self._interceptor)
        self.setPage(self._page)

    def createWindow(self, _kind):
        return self._popup() if self._popup is not None else None


def _button(text, callback, layout):
    b = QPushButton(text)
    b.clicked.connect(callback)
    layout.addWidget(b)
    return b


class PreviewWindow(QDialog):
    def __init__(self, profile, policy, context_ok, log, parent, import_task=None,
                 remember_task=None, source_url="", import_label="建立此場次任務"):
        super().__init__(parent, Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("威秀公開座位監測（不訂票）")
        self.resize(1050, 760)
        self._context_ok = context_ok
        self._log = log
        self.gate = RequestGate("PREVIEW")
        expected = policy.expected_identity if policy is not None else None
        if expected is not None:
            # Pin the two public IDs before the first GET, including redirects.
            self.gate.ids = (expected.cinema_code, expected.session_id)
        self.monitor = PreviewMonitor(policy)
        self._remember_task = remember_task
        self.source_url = saved_film_detail_url(source_url)
        self._import_task = import_task
        self._importing = False
        self.snapshot = None
        self._generation = 0
        self._loading = False
        self._closed = False
        self._seat_layout = None
        self._alert_tracker = None
        self._alert_unavailable = "候選提醒未啟用。"
        self._reported_measurement_count = 0
        layout = QVBoxLayout(self)
        self.status = QLabel("等待由官網場次清單開啟的公開座位預覽")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.details = QLabel("座位候選未確認；不選位、不保留、不購票。")
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.details)
        options = QHBoxLayout()
        self._preference_mode = _combo((("依任務設定", "TASK"), ("自訂條件", "CUSTOM")))
        self._row_zone = _combo((("不限前後", ANY), ("表格前段", EARLY_ROWS),
                                 ("表格中段", MIDDLE_ROWS), ("表格後段", LATE_ROWS)))
        self._column_zone = _combo((("不限左右", ANY), ("表格左段", LEFT_COLUMNS),
                                    ("表格中央", CENTER_COLUMNS), ("表格右段", RIGHT_COLUMNS)))
        self._zone_mode = _combo((("區域優先", PREFER), ("僅限區域", STRICT)))
        self._exact_rows = QLineEdit()
        self._exact_rows.setPlaceholderText("指定排（如 F,G）")
        self._exact_rows.setMaximumWidth(180)
        for widget in (self._preference_mode, self._row_zone, self._column_zone,
                       self._zone_mode, self._exact_rows):
            options.addWidget(widget)
        options.addStretch()
        layout.addLayout(options)
        self._candidate_status = QLabel("開始監測後，顯示符合條件的非售出候選。")
        self._candidate_status.setTextFormat(Qt.TextFormat.PlainText)
        self._candidate_status.setWordWrap(True)
        layout.addWidget(self._candidate_status)
        handoff_row = QHBoxLayout()
        handoff_label = QLabel("")
        handoff_label.setWordWrap(True)
        handoff_label.setTextFormat(Qt.TextFormat.PlainText)
        handoff_row.addWidget(handoff_label, 1)
        self.booking_button = QPushButton("前往官網購票")
        self.booking_button.setToolTip("僅開啟官方電影頁；請自行選擇指定場次及購票。")
        handoff_row.addWidget(self.booking_button)
        layout.addLayout(handoff_row)
        self._preview_handoff = PreviewBookingHandoff(
            self, getattr(parent, "booking_handoff_owner", None), self.booking_button,
            handoff_label, opener=lambda url: QDesktopServices.openUrl(QUrl(url)),
            now=lambda: datetime.now(TAIPEI), clock=monotonic,
        )
        self.booking_button.clicked.connect(self._preview_handoff.open_from_click)
        self._preference_mode.currentIndexChanged.connect(self._preference_changed)
        row = QHBoxLayout()
        row.addWidget(QLabel("刷新間隔："))
        self._interval_choice = _combo((
            ("依任務設定", None), ("5 秒", 5), ("10 秒", 10),
            ("15 秒", 15), ("30 秒", 30), ("60 秒", 60),
        ))
        self._interval_choice.setToolTip(
            "僅適用目前公開預覽視窗；快速刷新請短時間使用。"
            "上一個請求完成後才開始等待；遇到無效回應即停止。")
        row.addWidget(self._interval_choice)
        self._interval_choice.currentIndexChanged.connect(self._configure_refresh_interval)
        self.import_button = _button(import_label, self.import_screening, row)
        self.import_button.setVisible(import_task is not None)
        self.start_button = _button("開始監測", self.start, row)
        self.pause_button = _button("暫停", self.pause, row)
        self.resume_button = _button("繼續", self.resume, row)
        self.stop_button = _button("停止", self.stop, row)
        row.addStretch()
        layout.addLayout(row)
        self.view = _View(profile, self.gate, self)
        layout.addWidget(self.view, 1)
        self.view.loadStarted.connect(self._started)
        self.view.loadFinished.connect(self._finished)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._buttons()

    def _event(self, event):
        if event is None:
            return
        if self.monitor.state == "STOPPED":
            self._seat_layout = None
            self._alert_tracker = None
            self._candidate_status.setText("監測已停止；先前候選不代表目前狀態。")
        self._log("Public preview event: " + event)
        self._log("Public preview state: " + self.monitor.state)
        policy = self.monitor.policy
        interval = (f" | 間隔 {self.monitor.interval} 秒" if policy is not None
                    else " | 尚未建立任務")
        self.status.setText(f"公開監測：{self.monitor.state} / {event}" + interval)
        self._buttons()

    def _context(self):
        try:
            return not self._closed and bool(self._context_ok())
        except Exception:
            return False

    def _buttons(self):
        ready = (not self._closed and not self._loading and
                 self.snapshot is not None and self._context() and
                 self.gate.confirms(self.view.url().toString()))
        idle = ready and self.monitor.state == "IDLE" and not self._importing
        self.import_button.setEnabled(idle and self._import_task is not None)
        self.start_button.setEnabled(idle and self.monitor.policy is not None)
        self._interval_choice.setEnabled(idle and self.monitor.policy is not None)
        self.pause_button.setEnabled(self.monitor.running and not self.monitor.in_flight and not self._loading)
        self.resume_button.setEnabled(ready and self.monitor.state == "PAUSED")
        self.stop_button.setEnabled(self.monitor.state in ("RUNNING", "PAUSED"))
        self._preference_changed()
        sync_preview_handoff(self)

    def _configure_refresh_interval(self, *_):
        if self.monitor.configure_interval(self._interval_choice.currentData()):
            # Updating the choice never initiates a request.
            self._event("INTERVAL_CONFIGURED")

    def _preference_changed(self, *_):
        idle = (not self._closed and not self._loading and not self._importing
                and self.monitor.state == "IDLE")
        self._preference_mode.setEnabled(idle)
        custom = idle and self._preference_mode.currentData() == "CUSTOM"
        for widget in (self._row_zone, self._column_zone, self._zone_mode, self._exact_rows):
            widget.setEnabled(custom)

    def _selected_preference(self, policy):
        if self._preference_mode.currentData() == "TASK":
            return task_seat_preference(policy.seat_preference)
        if self._preference_mode.currentData() != "CUSTOM":
            raise ValueError("Invalid preference mode")
        rows = tuple(x for x in re.split(r"[,，\s]+", self._exact_rows.text().strip().upper()) if x)
        return SeatPreference(rows, self._row_zone.currentData(),
                              self._column_zone.currentData(), self._zone_mode.currentData())

    def _fail(self, reason):
        self._generation += 1
        self.snapshot = None
        self._loading = False
        self._event(self.monitor.stop(reason))
        self.view.stop()

    def _started(self):
        if self._closed or self.monitor.state == "STOPPED":
            return
        if self.monitor.state in ("RUNNING", "PAUSED") and not self.monitor.in_flight:
            self._fail("UNEXPECTED_NAVIGATION")
            return
        self._generation += 1
        self._loading = True
        self._seat_layout = None
        self._candidate_status.setText("正在更新候選座位……")
        self._buttons()

    def _finished(self, ok):
        if self._closed or self.monitor.state == "STOPPED":
            return
        if self.gate.blocked:
            self._fail(self.gate.block_reason or "REQUEST_BLOCKED")
            return
        if not ok or not self.gate.confirms(self.view.url().toString()):
            self._fail("LOAD_FAILED_OR_GET_NOT_CONFIRMED")
            return
        generation = self._generation
        url = self.view.url().toString()
        self.view.page().toHtml(lambda html: self._html(generation, url, html))

    def _html(self, generation, url, html):
        if self._closed or generation != self._generation or self.monitor.state == "STOPPED":
            return
        if url != self.view.url().toString() or not self.gate.confirms(url) or not self._context():
            self._fail("CONTEXT_CHANGED")
            return
        try:
            snap = parse_preview(html, url)
        except Exception:
            self._fail("PUBLIC_PREVIEW_PARSE_FAILED")
            return
        self._loading = False
        if self.monitor.in_flight:
            event = self.monitor.finish(snap, now=datetime.now(TAIPEI), clock=monotonic(),
                                        context_ok=self._context(), get_confirmed=self.gate.confirms(url))
            if self.monitor.state == "STOPPED":
                self._fail(event)
                return
        elif self.monitor.state == "IDLE":
            if self.monitor.policy is None:
                try:
                    draft_from_preview(snap, now=datetime.now(TAIPEI))
                except ValueError:
                    self._fail("IMPORT_PREVIEW_INVALID_OR_STALE")
                    return
                event = "PREVIEW_READY_FOR_IMPORT"
            else:
                event = "PREVIEW_LOADED" if self.monitor.policy.matches(snap) else "TASK_MISMATCH"
            if event == "TASK_MISMATCH":
                self._fail(event)
                return
        else:
            self._fail("UNEXPECTED_CAPTURE")
            return
        self.snapshot = snap
        self._capture_layout(html, url, snap)
        self._event(event)
        self._publish(snap)
        # Evaluate every accepted refresh, even if the candidate count did
        # not change. The layout may show different matching seat IDs.
        if self.monitor.running:
            self._notify(snap)
        elif self._seat_layout is not None:
            self._candidate_status.setText("座位排列已解析；開始監測後依設定顯示候選。")

    def _publish(self, snap):
        i = snap.identity
        self.details.setText(
            f"{i.movie} | {i.cinema} | {i.hall} | {i.showtime:%Y-%m-%d %H:%M}\n"
            f"場次 ID：{i.session_id} | 伺服器時間：{snap.server_time:%Y-%m-%d %H:%M:%S}\n"
            f"總座位：{snap.total_visible_seats} | 已售：{snap.sold} | "
            f"非售出候選：{snap.non_sold_candidates} | 輪椅：{snap.wheelchair}\n"
            "候選不等於可購買；連號未驗證；不可自動購票。"
        )
        self._log("Public preview HTTP method: GET")
        self._log(f"Public preview server time: {snap.server_time.isoformat()}")
        self._log(f"Public preview non-sold candidates: {snap.non_sold_candidates}")
        self._log("Public preview availability confirmed: False")
        self._log("Public preview booking ready: False")

    def _capture_layout(self, html, url, snap):
        self._seat_layout = None
        try:
            layout = analyze_seat_layout(html, url)
            if layout.snapshot != snap:
                raise ValueError("Snapshot mismatch")
            self._seat_layout = layout
        except Exception:
            self._candidate_status.setText("座位排列無法驗證；不發送候選提醒。")
            self._log("Seat alert layout: UNVERIFIED")

    def _start_candidate_alerts(self, remembered):
        self._alert_tracker = None
        self._alert_unavailable = "候選提醒未啟用。"
        p = self.monitor.policy
        # A previously saved exact identity is preferred. Legacy tasks may
        # use only the policy returned by the existing explicit-save path.
        if p.expected_identity is None:
            if (not isinstance(remembered, PreviewPolicy)
                    or remembered.expected_identity is None
                    or replace(remembered, expected_identity=None, source_url=p.source_url) != p):
                self._alert_unavailable = "尚未建立獨立場次綁定；候選提醒未啟用。"
                self._candidate_status.setText(self._alert_unavailable)
                self._log("Seat alert: INDEPENDENT_BINDING_REQUIRED")
                return
            p = remembered
        try:
            if not p.matches(self.snapshot):
                raise ValueError("Screening changed")
            preference = self._selected_preference(p)
            self._alert_tracker = SeatAlertTracker(SeatAlertPolicy(
                p.expected_identity, p.ticket_count, p.adjacent, preference,
                p.sound, p.notification,
            ))
        except Exception:
            self._alert_unavailable = "場次或座位偏好無法驗證；候選提醒未啟用。"
            self._candidate_status.setText(self._alert_unavailable)
            self._log("Seat alert: POLICY_REJECTED")

    def _notify(self, snap):
        clear_preview_handoff(self)
        tracker = self._alert_tracker
        if tracker is None:
            self._candidate_status.setText(self._alert_unavailable)
            return
        if (self._closed or self._loading or not self.monitor.running
                or self.monitor.in_flight or self.monitor.last is not snap
                or self.snapshot is not snap or self.monitor.deadline is None
                or monotonic() >= self.monitor.deadline):
            return
        if not self._context() or not self.gate.confirms(self.view.url().toString()):
            self._fail("CONTEXT_CHANGED")
            return
        layout = self._seat_layout
        if layout is None or layout.snapshot != snap:
            self._candidate_status.setText("座位排列未確認；本次不發送提醒。")
            return
        try:
            decision = tracker.evaluate(
                layout, now=datetime.now(TAIPEI), context_ok=self._context(),
                get_confirmed=self.gate.confirms(self.view.url().toString()),
            )
        except Exception:
            self._alert_tracker = None
            self._alert_unavailable = "候選分析失敗；候選提醒已停用。"
            self._candidate_status.setText(self._alert_unavailable)
            self._log("Seat alert: ANALYSIS_ERROR")
            return
        self._log("Seat alert event: " + decision.event)
        if decision.eligible_candidate_count is None:
            self._candidate_status.setText("本次候選分析未確認：" + decision.event)
            return
        tier = {"PREFERRED": "符合優先條件", "FALLBACK": "符合備選條件",
                "NONE": "未達票數或偏好條件"}.get(decision.match_tier, "未確認")
        groups = (" | 表格連續候選組：" + str(decision.group_window_count)
                  if decision.group_window_count is not None else "")
        codes = ", ".join(decision.example_seat_ids) or "無"
        self._candidate_status.setText(
            f"{tier} | 需求 {tracker.policy.ticket_count} 張 | "
            f"條件內候選 {decision.eligible_candidate_count} | "
            f"優先候選 {decision.preferred_candidate_count}{groups}\n"
            f"候選座號：{codes}（未確認可購買；物理連號未驗證）"
        )
        self._log(f"Seat alert tier: {decision.match_tier} | "
                  f"candidate examples: {codes} | availability confirmed: False")
        accept_preview_handoff(self, snap, decision)
        if not decision.alert_due:
            return
        # Recheck immediately before requesting local notification channels;
        # there is never any click, reservation, purchase, or network action.
        if (not self._context() or not self.gate.confirms(self.view.url().toString())
                or not self.monitor.running or monotonic() >= self.monitor.deadline):
            self._fail("CONTEXT_CHANGED")
            return
        self._log("Public preview alert: NON_SOLD_CANDIDATE_UNCONFIRMED")
        if decision.sound_requested:
            try:
                QApplication.beep()
                self._log("Seat alert sound: REQUESTED")
            except Exception:
                self._log("Seat alert sound: FAILED")
        if decision.notification_requested:
            try:
                QApplication.alert(self, 5000)
                self._log("Seat alert window: REQUESTED")
            except Exception:
                self._log("Seat alert window: FAILED")

    def import_screening(self):
        if not self.import_button.isEnabled():
            return
        snap = self.snapshot
        generation = self._generation
        self._importing = True
        self._buttons()

        def still_valid():
            return (not self._closed and self._generation == generation
                    and self.monitor.state == "IDLE" and self.snapshot is snap
                    and not self._loading and self._context()
                    and self.gate.confirms(self.view.url().toString()))

        try:
            policy = self._import_task(snap, self, still_valid)
        except Exception:
            policy = None
            self._log("Public preview import: FAILED")
        finally:
            self._importing = False
        if self._closed or self.monitor.state == "STOPPED":
            return
        if policy is not None:
            if not still_valid() or not policy.matches(snap):
                self._fail("IMPORT_CONTEXT_CHANGED")
                return
            self.monitor = PreviewMonitor(policy)
            self._interval_choice.setCurrentIndex(0)
            self._import_task = None
            self.import_button.hide()
            self._event("TASK_IMPORTED")
        else:
            self._buttons()

    def start(self):
        if not self.start_button.isEnabled():
            return
        event = self.monitor.start(
            self.snapshot, now=datetime.now(TAIPEI), clock=monotonic(),
            context_ok=self._context(), get_confirmed=self.gate.confirms(self.view.url().toString())
        )
        self._event(event)
        if event == "BASELINE":
            # Explicit Start on the chosen public preview remembers a legacy
            # task's exact primary screening. No extra network request.
            remembered = None
            if self._remember_task is not None:
                try:
                    remembered = self._remember_task(self.snapshot, self.source_url)
                except Exception:
                    self._log("Public preview binding: SAVE_FAILED")
            self._publish(self.snapshot)
            self._start_candidate_alerts(remembered)
            self._notify(self.snapshot)

    def pause(self):
        if self.pause_button.isEnabled():
            self._event(self.monitor.pause())

    def resume(self):
        if self.resume_button.isEnabled():
            self._event(self.monitor.resume(
                now=datetime.now(TAIPEI), clock=monotonic(), context_ok=self._context(),
                get_confirmed=self.gate.confirms(self.view.url().toString())
            ))

    def stop(self):
        self._fail("USER_STOPPED")

    def _tick(self):
        if self._closed or self.monitor.state == "STOPPED":
            return
        count = self.gate.measurement_blocked_count
        if count != self._reported_measurement_count:
            self._reported_measurement_count = count
            self._log(f"Public preview measurement POSTs blocked: {count}")
        if not self._context():
            self._fail("CONTEXT_CHANGED")
            return
        if self.gate.blocked:
            self._fail(self.gate.block_reason or "REQUEST_BLOCKED")
            return
        if self.monitor.state == "PAUSED" and (
                monotonic() >= self.monitor.deadline or
                datetime.now(TAIPEI) >= self.monitor.last.identity.showtime):
            self._fail("CONTEXT_EXPIRED_OR_CHANGED")
            return
        event = self.monitor.tick(now=datetime.now(TAIPEI), clock=monotonic(),
                                  context_ok=self._context())
        if event == "REFRESH_DUE":
            if self._loading or not self.gate.confirms(self.view.url().toString()) or not self.gate.begin_refresh():
                self._fail("REFRESH_NOT_SAFE")
                return
            self._event(event)
            # Reload only the validated public GET preview, never SelectSeats.
            self.view.reload()
        elif event:
            self._fail(event)
        else:
            self._buttons()

    def closeEvent(self, event):
        self._closed = True
        clear_preview_handoff(self)
        self.timer.stop()
        self._generation += 1
        self.snapshot = None
        self._seat_layout = None
        self._alert_tracker = None
        self.monitor.stop("WINDOW_CLOSED")
        self.view.stop()
        self._log("Public preview event: WINDOW_CLOSED")
        super().closeEvent(event)


class PublicPreviewLauncher(QDialog):
    """One official listing and at most one independently opened preview."""
    def __init__(self, policy, context_ok, log, parent, import_task=None,
                 remember_task=None, import_label="建立此場次任務",
                 title="威秀公開座位監測：選擇場次", selection_hint=""):
        super().__init__(parent, Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(title)
        self.resize(1100, 760)
        self.policy = policy
        self.import_task = import_task
        self.import_label = import_label
        self.remember_task = remember_task
        # The owner supplies the current task and sidecar binding at click time.
        self.booking_handoff_owner = parent
        self.context_ok = context_ok
        self.log = log
        self.preview = None
        self.listing = None
        self.closed = False
        self.profile = QWebEngineProfile(QApplication.instance())
        profile = self.profile
        # The profile must outlive all pages; defer deletion after destruction.
        self.destroyed.connect(lambda *_: QTimer.singleShot(0, profile.deleteLater))
        self.layout = QVBoxLayout(self)
        tip = QLabel("選擇電影、影城，點擊場次旁的藍色座椅圖示。")
        tip.setWordWrap(True)
        self.layout.addWidget(tip)
        if selection_hint:
            hint = QLabel(selection_hint)
            hint.setTextFormat(Qt.TextFormat.PlainText)
            hint.setWordWrap(True)
            self.layout.addWidget(hint)
        row = QHBoxLayout()
        self.direct_button = _button("開啟對應電影", self.open_saved_preview, row)
        self.direct_button.setVisible(self._has_saved_preview())
        self.catalog_button = _button("熱售中", self.open_catalog, row)
        self.coming_button = _button("即將上映", self.open_coming, row)
        self.back_button = _button("上一頁", self.go_back, row)
        self.url_button = _button("開啟指定網址", self.open_address, row)
        row.addStretch()
        self.layout.addLayout(row)
        self.message = QLabel("正在載入官網電影清單...")
        self.message.setWordWrap(True)
        self.layout.addWidget(self.message)
        self.saved_details = QLabel("")
        self.saved_details.setWordWrap(True)
        self.layout.addWidget(self.saved_details)
        self._update_saved_details()
        self.listing = _View(self.profile, RequestGate("CATALOG"), self)
        self.layout.addWidget(self.listing, 1)
        self.listing.page().newWindowRequested.connect(self._route_popup)
        self.listing.loadFinished.connect(self._catalog_loaded)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._check_context)
        self.timer.start()
        if self._has_saved_preview():
            QTimer.singleShot(0, self.open_saved_preview)
        else:
            QTimer.singleShot(0, self.open_catalog)

    def _has_saved_preview(self):
        return self.policy is not None and self.policy.expected_identity is not None

    def _update_saved_details(self):
        if not self._has_saved_preview():
            self.saved_details.clear()
            return
        i = self.policy.expected_identity
        self.saved_details.setText(
            f"已指定：{i.movie} | {i.cinema} | {i.hall} | {i.showtime:%Y-%m-%d %H:%M} "
            f"| 場次 ID：{i.session_id}。請選擇此場次旁的藍色座椅。")

    def show_current_preview(self):
        # Called from the main toolbar when the launcher already exists.
        try:
            valid = not self.closed and bool(self.context_ok())
        except Exception:
            valid = False
        if not valid:
            return
        if self.preview is not None:
            self.preview.showNormal()
            self.preview.raise_()
            self.preview.activateWindow()
        elif self._has_saved_preview():
            self.open_saved_preview()

    def open_saved_preview(self):
        if (self.closed or self.preview is not None or not self.context_ok()
                or not self._has_saved_preview()):
            return
        expected = self.policy.expected_identity
        if datetime.now(TAIPEI) >= expected.showtime:
            self.log("Public preview reopen: EXPIRED")
            self.message.setText("已儲存場次已過期，請建立新任務。")
            return
        # The public preview endpoint may redirect when opened without the
        # official page's ordinary navigation. Do not request it directly.
        url = saved_film_detail_url(self.policy.source_url)
        if url:
            self.log("Public preview reopen: OPEN_SAVED_FILM")
            self.message.setText("正在開啟已記錄的官方電影頁，請由官網點選指定場次座椅。")
            self._navigate_catalog(url)
        else:
            self.log("Public preview reopen: LEGACY_SOURCE_REQUIRED")
            self.message.setText("舊任務尚未保存電影頁；首次選擇相同場次並開始監測後即可記住。")
            self.open_catalog()

    def _remember_screening(self, snapshot, source_url=""):
        if self.remember_task is None:
            return
        if self._has_saved_preview() and snapshot.identity != self.policy.expected_identity:
            return
        policy = self.remember_task(snapshot, source_url)
        if policy is not None:
            self.policy = policy
            self.direct_button.setVisible(self._has_saved_preview())
            self._update_saved_details()
            if policy.source_url:
                self.remember_task = None
        return policy

    def _check_context(self):
        try:
            valid = bool(self.context_ok())
        except Exception:
            valid = False
        if not valid:
            self.log("Public preview event: TASK_CONTEXT_CHANGED")
            self.close()

    def _catalog_loaded(self, ok):
        if self.closed:
            return
        if ok and catalog_page_allowed(self.listing.url().toString()):
            if self._has_saved_preview() and not self.policy.source_url:
                self.message.setText("首次請選擇下方指定場次，開始監測後即可記住電影頁。")
            elif self._has_saved_preview():
                self.message.setText("請選擇下方指定場次旁的藍色座椅圖示。")
            else:
                self.message.setText("請選擇電影和場次旁座椅圖示。")
            self.log("Public catalog: LOADED")
        else:
            self.message.setText("頁面載入失敗或已攔截非公開電影頁；請點熱售中或上一頁。")
            self.log("Public catalog: LOAD_FAILED_OR_BLOCKED")

    def _navigate_catalog(self, url):
        if self.closed or not self.context_ok() or self.preview is not None:
            return
        if catalog_page_allowed(url):
            self.listing.load(QUrl(url))

    def open_catalog(self):
        self._navigate_catalog(PUBLIC_CATALOG_URL)

    def open_coming(self):
        self._navigate_catalog(PUBLIC_COMING_URL)

    def go_back(self):
        if not self.closed and self.preview is None and self.context_ok():
            self.listing.back()

    def open_address(self):
        if self.closed or self.preview is not None or not self.context_ok():
            return
        url, ok = QInputDialog.getText(self, "開啟指定網址",
                                       "威秀官網電影介紹網址")
        if ok:
            if catalog_page_allowed(url.strip()):
                self._navigate_catalog(url.strip())
            else:
                self.message.setText("只允許威秀公開電影頁。")

    def _route_popup(self, request):
        if self.closed or self.preview is not None or not self.context_ok():
            return
        kind = catalog_popup_kind(request.requestedUrl().toString(),
                                  request.isUserInitiated())
        if kind == "CATALOG":
            request.openIn(self.listing.page())
        elif kind == "PREVIEW":
            view = self._open_preview()
            if view is not None:
                request.openIn(view.page())
        else:
            self.log("Public catalog popup: BLOCKED")

    def _open_preview(self):
        if self.closed or not self.context_ok() or self.preview is not None:
            return None
        self.preview = PreviewWindow(
            self.profile, self.policy, self.context_ok, self.log, self,
            import_task=self._import_screening if self.import_task is not None else None,
            remember_task=self._remember_screening if self.remember_task is not None else None,
            source_url=saved_film_detail_url(self.listing.url().toString()),
            import_label=self.import_label,
        )
        self.preview.destroyed.connect(self._clear_preview)
        self.preview.show()
        return self.preview.view

    def _import_screening(self, snapshot, parent, still_valid):
        policy = self.import_task(snapshot, parent, still_valid)
        if policy is not None:
            self.policy = policy
            self.import_task = None
            self.direct_button.setVisible(self._has_saved_preview())
            self._update_saved_details()
        return policy

    def _clear_preview(self, *_):
        self.preview = None

    def closeEvent(self, event):
        self.closed = True
        self.timer.stop()
        if self.preview is not None:
            self.preview.close()
        if self.listing is not None:
            self.listing.stop()
        self.log("Public preview launcher: CLOSED")
        super().closeEvent(event)

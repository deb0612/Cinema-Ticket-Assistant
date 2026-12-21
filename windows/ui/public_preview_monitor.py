"""Independent read-only public preview browser and bounded timer."""
from datetime import datetime
from time import monotonic

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QInputDialog, QPushButton,
    QVBoxLayout,
)
from PySide6.QtWebEngineCore import (
    QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor,
    QWebEngineUrlRequestInfo,
)
from PySide6.QtWebEngineWidgets import QWebEngineView

from windows.browser.vieshow_public_seat_preview import TAIPEI, parse_preview
from windows.core.public_preview_monitor import (
    PreviewMonitor, RequestGate, draft_from_preview,
    PUBLIC_CATALOG_URL, PUBLIC_COMING_URL, catalog_page_allowed, catalog_popup_kind,
    saved_film_detail_url,
)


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
                 remember_task=None, source_url=""):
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
        self._last_baseline_alert = False
        self._reported_measurement_count = 0
        layout = QVBoxLayout(self)
        self.status = QLabel("等待由官網場次清單開啟的公開座位預覽")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.details = QLabel("座位候選未確認；不選位、不保留、不購票。")
        self.details.setWordWrap(True)
        layout.addWidget(self.details)
        row = QHBoxLayout()
        self.import_button = _button("建立此場次任務", self.import_screening, row)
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
        self._log("Public preview event: " + event)
        self._log("Public preview state: " + self.monitor.state)
        policy = self.monitor.policy
        interval = (f" | 間隔 {policy.interval} 秒" if policy is not None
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
        self.pause_button.setEnabled(self.monitor.running and not self.monitor.in_flight and not self._loading)
        self.resume_button.setEnabled(ready and self.monitor.state == "PAUSED")
        self.stop_button.setEnabled(self.monitor.state in ("RUNNING", "PAUSED"))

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
        self._event(event)
        self._publish(snap)
        if event == "CANDIDATE_INCREASE":
            self._notify(snap)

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

    def _notify(self, snap):
        p = self.monitor.policy
        if snap.non_sold_candidates < p.ticket_count:
            return
        self._log("Public preview alert: NON_SOLD_CANDIDATE_UNCONFIRMED")
        if p.adjacent:
            self._log("Public preview adjacency: NOT_VERIFIED")
        if p.sound:
            QApplication.beep()
        if p.notification:
            QApplication.alert(self, 5000)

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
            if self._remember_task is not None:
                try:
                    self._remember_task(self.snapshot, self.source_url)
                except Exception:
                    self._log("Public preview binding: SAVE_FAILED")
            self._publish(self.snapshot)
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
        self.timer.stop()
        self._generation += 1
        self.snapshot = None
        self.monitor.stop("WINDOW_CLOSED")
        self.view.stop()
        self._log("Public preview event: WINDOW_CLOSED")
        super().closeEvent(event)


class PublicPreviewLauncher(QDialog):
    """One official listing and at most one independently opened preview."""
    def __init__(self, policy, context_ok, log, parent, import_task=None,
                 remember_task=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("威秀公開座位監測：選擇場次")
        self.resize(1100, 760)
        self.policy = policy
        self.import_task = import_task
        self.remember_task = remember_task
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
            source_url=saved_film_detail_url(self.listing.url().toString())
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

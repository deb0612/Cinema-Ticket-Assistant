"""Offline GUI wiring tests: no QWebEngine view or network is created."""
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import Mock, patch

from windows.browser.vieshow_public_seat_preview import TAIPEI, parse_preview
from windows.core.public_preview_monitor import PreviewPolicy
from windows.core.task_model import BookingTask
from windows.storage.public_preview_binding import (
    PreviewBindingStore, SavedPreviewBinding, preview_identity_url,
)
from windows.tests.test_vieshow_public_seat_preview import fixture, URL
from windows.ui.public_preview_monitor import PublicPreviewLauncher, PreviewWindow
from windows.ui.main_window import MainWindow

FILM = "https://www.vscinemas.com.tw/VsWeb/film/detail.aspx?id=123"


class TestDirectPreviewGUI(TestCase):
    def setUp(self):
        now = datetime.now(TAIPEI).replace(microsecond=0)
        i = parse_preview(fixture(), URL).identity
        i = replace(i, showtime=(now+timedelta(days=1)).replace(second=0))
        self.snap = replace(parse_preview(fixture(), URL), identity=i, server_time=now)
        self.task = BookingTask(movie_name=i.movie, preferred_location=i.cinema,
                                movie_date=i.showtime.strftime("%Y-%m-%d"),
                                preferred_showtime=i.showtime.strftime("%H:%M"))
        self.policy = PreviewPolicy.from_task(self.task)
        self.saved = SavedPreviewBinding.from_snapshot(self.task, self.snap, now=now, source_url=FILM)
        self.bound = self.saved.policy_for(self.task, now=now)

    def launcher(self, policy):
        f = SimpleNamespace(
            closed=False, preview=None, context_ok=Mock(return_value=True),
            policy=policy, log=Mock(), message=Mock(), _open_preview=Mock(),
            _navigate_catalog=Mock(), open_catalog=Mock(),
            remember_task=Mock(return_value=self.bound), direct_button=Mock(),
            _update_saved_details=Mock(),
        )
        f._has_saved_preview = lambda: PublicPreviewLauncher._has_saved_preview(f)
        return f

    def test_saved_screening_opens_movie_not_preview_endpoint(self):
        f = self.launcher(self.bound)
        PublicPreviewLauncher.open_saved_preview(f)
        f._navigate_catalog.assert_called_once_with(FILM)
        f._open_preview.assert_not_called()
        f.open_catalog.assert_not_called()

    def test_legacy_screening_opens_catalog_once_not_direct_endpoint(self):
        f = self.launcher(replace(self.bound, source_url=""))
        PublicPreviewLauncher.open_saved_preview(f)
        f.open_catalog.assert_called_once_with()
        f._open_preview.assert_not_called()
        f._navigate_catalog.assert_not_called()

    def test_expired_saved_screening_does_not_load(self):
        bound = replace(self.bound, expected_identity=replace(
            self.saved.identity, showtime=datetime.now(TAIPEI)-timedelta(minutes=1)))
        f = self.launcher(bound)
        PublicPreviewLauncher.open_saved_preview(f)
        f._open_preview.assert_not_called()
        f._navigate_catalog.assert_not_called()
        f.open_catalog.assert_not_called()

    def test_unbound_or_changed_context_never_loads_direct(self):
        f = self.launcher(self.policy)
        PublicPreviewLauncher.open_saved_preview(f)
        f._open_preview.assert_not_called()
        f.policy = self.bound
        f.context_ok.return_value = False
        PublicPreviewLauncher.open_saved_preview(f)
        f._open_preview.assert_not_called()
        f._navigate_catalog.assert_not_called()
        f.open_catalog.assert_not_called()

    def test_existing_launcher_reopens_or_raises_saved_preview(self):
        f = self.launcher(self.bound)
        f.open_saved_preview = Mock()
        PublicPreviewLauncher.show_current_preview(f)
        f.open_saved_preview.assert_called_once_with()
        f.open_saved_preview.reset_mock()
        f.preview = Mock()
        PublicPreviewLauncher.show_current_preview(f)
        f.preview.activateWindow.assert_called_once_with()
        f.open_saved_preview.assert_not_called()

    def test_manual_matching_start_remembers_once(self):
        f = self.launcher(self.policy)
        remember = f.remember_task
        result = PublicPreviewLauncher._remember_screening(f, self.snap, FILM)
        self.assertEqual(result, self.bound)
        self.assertIsNone(PublicPreviewLauncher._remember_screening(f, self.snap, FILM))
        remember.assert_called_once_with(self.snap, FILM)
        self.assertEqual(f.policy.expected_identity, self.snap.identity)
        f.direct_button.setVisible.assert_called_once_with(True)

    def test_legacy_exact_session_can_save_source(self):
        f = self.launcher(replace(self.bound, source_url=""))
        remember = f.remember_task
        wrong = replace(self.snap, identity=replace(self.snap.identity, session_id="494675"))
        PublicPreviewLauncher._remember_screening(f, wrong, FILM)
        remember.assert_not_called()
        PublicPreviewLauncher._remember_screening(f, self.snap, FILM)
        remember.assert_called_once_with(self.snap, FILM)
        self.assertEqual(f.policy.source_url, FILM)

    def test_preview_baseline_notifies_binding_callback(self):
        f = SimpleNamespace(start_button=Mock(), monitor=Mock(), snapshot=self.snap,
                            _context=Mock(return_value=True), gate=Mock(), view=Mock(),
                            _event=Mock(), _remember_task=Mock(), _publish=Mock(),
                            _notify=Mock(), _start_candidate_alerts=Mock(), _log=Mock(), source_url=FILM)
        f.start_button.isEnabled.return_value = True
        f.gate.confirms.return_value = True
        f.monitor.start.return_value = "BASELINE"
        PreviewWindow.start(f)
        f._remember_task.assert_called_once_with(self.snap, FILM)
        f._remember_task.reset_mock()
        f.monitor.start.return_value = "UNVERIFIED_OR_STALE_PREVIEW"
        PreviewWindow.start(f)
        f._remember_task.assert_not_called()

    def test_main_window_reopens_saved_movie_with_exact_screening(self):
        with TemporaryDirectory() as directory:
            db = SimpleNamespace(db_path=Path(directory)/"tasks.db",
                                 get_task=Mock(return_value=self.task))
            PreviewBindingStore(db.db_path).save(self.saved)
            f = SimpleNamespace(
                _capture_closing=False, _public_monitor_open=Mock(return_value=False),
                _seat_monitor_controller=SimpleNamespace(active=False,paused=False),
                capture_engine=SimpleNamespace(is_busy=False), database=db,
                selected_task_id=Mock(return_value=self.task.task_id), write_log=Mock(),
                _public_preview_closed=Mock(), _monitor_update_actions=Mock(),
            )
            with patch("windows.ui.public_preview_monitor.PublicPreviewLauncher") as launcher:
                MainWindow.open_public_preview_monitor(f)
                launcher.assert_called_once()
                args, kwargs = launcher.call_args
                self.assertEqual(args[0].expected_identity, self.saved.identity)
                self.assertEqual(args[0].source_url, FILM)
                self.assertIsNone(kwargs["remember_task"])
                self.assertTrue(args[1]())


    def test_main_window_legacy_migration_rejects_wrong_session(self):
        with TemporaryDirectory() as directory:
            db = SimpleNamespace(db_path=Path(directory)/"tasks.db",
                                 get_task=Mock(return_value=self.task))
            store = PreviewBindingStore(db.db_path)
            store.save(replace(self.saved, source_url=""))
            f = SimpleNamespace(
                _capture_closing=False, _public_monitor_open=Mock(return_value=False),
                _seat_monitor_controller=SimpleNamespace(active=False,paused=False),
                capture_engine=SimpleNamespace(is_busy=False), database=db,
                selected_task_id=Mock(return_value=self.task.task_id), write_log=Mock(),
                _public_preview_closed=Mock(), _monitor_update_actions=Mock(),
            )
            with patch("windows.ui.public_preview_monitor.PublicPreviewLauncher") as launcher:
                MainWindow.open_public_preview_monitor(f)
                args, kwargs = launcher.call_args
                self.assertEqual(args[0].source_url, "")
                remember = kwargs["remember_task"]
                wrong = replace(self.snap, identity=replace(self.snap.identity, session_id="494675"))
                self.assertIsNone(remember(wrong, FILM))
                self.assertEqual(store.load(self.task, now=datetime.now(TAIPEI)).source_url, "")
                policy = remember(self.snap, FILM)
                self.assertEqual(policy.expected_identity, self.snap.identity)
                self.assertEqual(policy.source_url, FILM)
                self.assertEqual(store.load(self.task, now=datetime.now(TAIPEI)).source_url, FILM)


if __name__ == "__main__":
    main(verbosity=2)

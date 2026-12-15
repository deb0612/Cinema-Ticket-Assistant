import os
import unittest
from pathlib import Path
from unittest.mock import PropertyMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from windows.ui.main_window import MainWindow


class TestGuiBrowserMode(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = (
            QApplication.instance()
            or QApplication([])
        )
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.window = MainWindow()
        self.browser = self.window.browser
        self.engine = self.window.capture_engine

        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.browser.close()
        self.app.processEvents()

        self.browser.deleteLater()
        self.window.deleteLater()
        self.app.processEvents()

    def detach(self):
        result = self.window.set_browser_mode(
            "DETACHED"
        )
        self.app.processEvents()
        self.assertTrue(result)

    def embed(self):
        result = self.window.set_browser_mode(
            "EMBEDDED"
        )
        self.app.processEvents()
        self.assertTrue(result)

    def test_01_initial_embedded_mode(self):
        self.assertEqual(
            self.window.browser_mode,
            "EMBEDDED"
        )
        self.assertFalse(self.browser.isWindow())

    def test_02_detached_mode(self):
        self.detach()

        self.assertEqual(
            self.window.browser_mode,
            "DETACHED"
        )
        self.assertTrue(self.browser.isWindow())
        self.assertIsNone(
            self.browser.parentWidget()
        )

    def test_03_return_to_embedded(self):
        self.detach()
        self.embed()

        self.assertEqual(
            self.window.browser_mode,
            "EMBEDDED"
        )
        self.assertFalse(self.browser.isWindow())
        self.assertIsNotNone(
            self.browser.parentWidget()
        )

    def test_04_browser_identity_preserved(self):
        self.detach()
        self.assertIs(
            self.window.browser,
            self.browser
        )

        self.embed()
        self.assertIs(
            self.window.browser,
            self.browser
        )

    def test_05_repeated_switching(self):
        for _ in range(3):
            self.detach()
            self.embed()

        self.assertEqual(
            self.window.browser_mode,
            "EMBEDDED"
        )

    def test_06_same_mode_is_idempotent(self):
        self.detach()
        self.detach()

        self.assertEqual(
            self.window.browser_mode,
            "DETACHED"
        )
        self.assertIs(
            self.window.browser,
            self.browser
        )

    def test_07_invalid_mode_rejected(self):
        with self.assertRaises(ValueError):
            self.window.set_browser_mode(
                "INVALID"
            )

        self.assertEqual(
            self.window.browser_mode,
            "EMBEDDED"
        )

    def test_08_busy_capture_blocks_switch(self):
        with patch.object(
            type(self.engine),
            "is_busy",
            new_callable=PropertyMock,
            return_value=True,
        ):
            result = self.window.set_browser_mode(
                "DETACHED"
            )

        self.assertFalse(result)
        self.assertEqual(
            self.window.browser_mode,
            "EMBEDDED"
        )

    def test_09_close_detached_browser(self):
        self.detach()
        self.browser.close()
        self.app.processEvents()

        self.assertFalse(
            self.browser.isVisible()
        )
        self.assertEqual(
            self.window.browser_mode,
            "DETACHED"
        )

    def test_10_reopen_detached_browser(self):
        self.detach()
        self.browser.close()
        self.app.processEvents()

        self.window.show_browser_window()
        self.app.processEvents()

        self.assertTrue(
            self.browser.isVisible()
        )
        self.assertIs(
            self.window.browser,
            self.browser
        )

    def test_11_main_window_closes_browser(self):
        self.detach()
        self.window.close()
        self.app.processEvents()

        self.assertFalse(
            self.browser.isVisible()
        )

    def test_12_capture_engine_preserved(self):
        self.detach()

        self.assertIs(
            self.window.capture_engine,
            self.engine
        )
        self.assertIs(
            self.engine.browser,
            self.browser
        )

        self.embed()

        self.assertIs(
            self.window.capture_engine,
            self.engine
        )
        self.assertIs(
            self.engine.browser,
            self.browser
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)

import unittest
from unittest.mock import patch

from windows.browser import session_dom_inspector as dom


class TestSessionDOMParser(unittest.TestCase):

    def parse(self, html):
        parser = dom.SessionDOMParser()
        parser.feed(html)
        parser.close()
        return parser.candidates()

    def categories(self, html):
        return {
            item.category
            for item in self.parse(html)
        }

    def test_01_version(self):
        self.assertEqual(
            dom.DOM_INSPECTOR_VERSION, "1.0.0"
        )

    def test_02_session_attribute(self):
        self.assertIn(
            "SESSION",
            self.categories(
                '<a data-txtsessionid="123456">Link</a>'
            ),
        )

    def test_03_cinema_attribute(self):
        self.assertIn(
            "CINEMA_CODE",
            self.categories(
                '<a data-cinemacode="35">Link</a>'
            ),
        )

    def test_04_movie_heading(self):
        self.assertIn(
            "MOVIE_CANDIDATE",
            self.categories("<h2>Example Movie</h2>"),
        )

    def test_05_date_and_time(self):
        self.assertEqual(
            self.categories(
                "<span>2026/12/16 08:15</span>"
            ),
            {"DATE", "TIME"},
        )

    def test_06_countdown(self):
        self.assertEqual(
            self.categories(
                "<div>\u6642\u9593\u5269\u9918 03:42</div>"
            ),
            {"COUNTDOWN", "TIME"},
        )

    def test_07_hall(self):
        self.assertIn(
            "HALL",
            self.categories(
                "<span>\u7b2c6\u5ef3</span>"
            ),
        )

    def test_08_cinema_name(self):
        self.assertIn(
            "CINEMA_NAME",
            self.categories(
                "<span>Example\u5a01\u79c0\u5f71\u57ce</span>"
            ),
        )

    def test_09_ancestor_path(self):
        items = self.parse(
            '<div class="row">'
            '<span>08:15</span></div>'
        )

        self.assertEqual(
            items[0].ancestor_path,
            ("div.row",),
        )

    def test_10_duplicate_candidates(self):
        items = self.parse(
            "<span>08:15 09:30</span>"
        )

        self.assertEqual(len(items), 1)
        self.assertEqual(
            items[0].occurrence_count, 2
        )

    def test_11_missing_fields(self):
        self.assertEqual(
            self.parse("<div>Nothing</div>"),
            (),
        )

    def test_12_sensitive_values(self):
        items = self.parse(
            '<a data-txtsessionid="SECRET_SESSION" '
            'id="SECRET_ID" '
            'class="row SECRET_CLASS" '
            'href="/?token=SECRET_TOKEN">'
            'SECRET_TEXT</a>'
        )

        self.assertEqual(len(items), 1)
        self.assertNotIn("SECRET", repr(items))
        self.assertEqual(
            items[0].element_classes,
            ("row",),
        )

    def test_13_script_style_exclusion(self):
        self.assertEqual(
            self.parse(
                "<script>08:15</script>"
                "<style>09:30</style>"
            ),
            (),
        )

    def test_14_hidden_exclusion(self):
        self.assertEqual(
            self.parse(
                '<div hidden><span>08:15</span></div>'
            ),
            (),
        )

    def test_15_void_tag_handling(self):
        items = self.parse(
            "<div><input><br><span>08:15</span></div>"
        )

        self.assertEqual(
            items[0].ancestor_path,
            ("div",),
        )

    def test_16_depth_limit(self):
        with patch.object(dom, "MAX_DOM_DEPTH", 2):
            with self.assertRaises(dom.DOMLimitError):
                self.parse("<div><div><div>Text")

    def test_17_node_limit(self):
        with patch.object(dom, "MAX_DOM_NODES", 2):
            with self.assertRaises(dom.DOMLimitError):
                self.parse("<div><span>Text</span></div>")

    def test_18_candidate_limit(self):
        with patch.object(dom, "MAX_CANDIDATES", 1):
            with self.assertRaises(dom.DOMLimitError):
                self.parse(
                    "<span>2026/12/16 08:15</span>"
                )

    def test_19_invalid_capture(self):
        report = dom.SessionDOMInspector.analyze(None)

        self.assertEqual(
            report.status,
            dom.InspectionStatus.INVALID_CAPTURE,
        )

    def test_20_fail_closed(self):
        report = dom.DOMInspectionReport(
            status=dom.InspectionStatus.SUCCESS
        )

        self.assertFalse(report.session_verified)
        self.assertFalse(report.is_booking_ready)


if __name__ == "__main__":
    unittest.main()

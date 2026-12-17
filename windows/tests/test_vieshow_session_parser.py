import unittest

from windows.browser.vieshow_session_parser import (
    PARSER_VERSION,
    parse_vieshow_session_candidates as parse,
)


HTML = """
<html><body><form>
<div class="col-md-12">
<a data-cinemacode="35" data-txtsessionid="181374"></a>
</div>
<div class="main col-lg-8 col-lg-pull-4 col-sm-6 col-sm-pull-6">
<div class="tab-content clear-style">
<div id="pill-1" class="tab-pane active">
<div class="listing-item mb-20">
<div class="row grid-space-0">
<div class="col-sm-9 col-lg-7 col-md-6 col-xs-9">
<h3><strong>Example Movie</strong></h3>
<p>Example English Title</p>
</div>
</div>
</div>
<div class="listing-item mb-20 section dark-translucent-bg">
<div class="row grid-space-0">
<div class="call-to-action text-center">
<h2 class="title">\u9078\u64c7\u5ea7\u4f4d</h2>
</div>
</div>
</div>
</div>
</div>
<div class="col-lg-3 col-md-4 col-sm-12 col-xs-12">
<p class="text-primary">\u6797\u53e3\u5a01\u79c0\u5f71\u57ce</p>
<p class="text-primary">2026/12/16 08:15</p>
<p class="text-primary">\u7b2c6\u5ef3</p>
</div>
</div>
<aside class="col-lg-4 col-sm-6">
<h4>\u6642\u9593\u5269\u9918<label>03:42</label></h4>
</aside>
</form></body></html>
"""


class TestVieShowSessionParser(unittest.TestCase):

    def test_version(self):
        self.assertEqual(PARSER_VERSION, "1.0.1")

    def test_complete(self):
        result = parse(HTML)
        self.assertEqual(result.status, "CANDIDATE_COMPLETE")
        self.assertEqual(len(result.values), 7)

    def test_session_id(self):
        self.assertEqual(dict(parse(HTML).values)["SESSION_ID"], "181374")

    def test_cinema_code(self):
        self.assertEqual(dict(parse(HTML).values)["CINEMA_CODE"], "35")

    def test_movie(self):
        self.assertEqual(dict(parse(HTML).values)["MOVIE_NAME"], "Example Movie")

    def test_date(self):
        self.assertEqual(dict(parse(HTML).values)["MOVIE_DATE"], "2026-12-16")

    def test_showtime(self):
        self.assertEqual(dict(parse(HTML).values)["SHOWTIME"], "08:15")

    def test_countdown_excluded(self):
        self.assertNotIn("03:42", dict(parse(HTML).values).values())

    def test_hall(self):
        self.assertEqual(dict(parse(HTML).values)["HALL_NAME"], "\u7b2c6\u5ef3")

    def test_no_evidence(self):
        self.assertEqual(parse("<html></html>").status, "NO_EVIDENCE")

    def test_missing_movie(self):
        html = HTML.replace(
            '<h3><strong>Example Movie</strong></h3>', ""
        )
        self.assertEqual(parse(html).status, "INCOMPLETE")

    def test_duplicate_movie(self):
        html = HTML.replace(
            "</h3>", '</h3><h3><strong>Other Movie</strong></h3>'
        )
        self.assertEqual(parse(html).status, "AMBIGUOUS")

    def test_duplicate_session(self):
        html = HTML.replace(
            "</a>", '</a><a data-cinemacode="35" data-txtsessionid="99"></a>'
        )
        self.assertEqual(parse(html).status, "AMBIGUOUS")

    def test_unpaired_attributes(self):
        html = HTML.replace(' data-cinemacode="35"', "")
        self.assertEqual(parse(html).status, "CONFLICT")

    def test_invalid_session(self):
        html = HTML.replace("181374", "not-a-session")
        self.assertEqual(parse(html).status, "CONFLICT")

    def test_invalid_date(self):
        html = HTML.replace("2026/12/16", "2026/02/30")
        self.assertEqual(parse(html).status, "ERROR")

    def test_hidden_movie(self):
        html = HTML.replace('<strong>', '<strong hidden>')
        self.assertEqual(parse(html).status, "INCOMPLETE")

    def test_script_excluded(self):
        html = HTML.replace(
            "</body>", "<script>12:34</script></body>"
        )
        self.assertEqual(parse(html).status, "CANDIDATE_COMPLETE")

    def test_html_limit(self):
        self.assertEqual(parse("x" * 5000001).status, "HTML_TOO_LARGE")

    def test_depth_limit(self):
        self.assertEqual(parse("<div>" * 65 + "</div>" * 65).status, "ERROR")

    def test_unbalanced_html(self):
        self.assertEqual(parse("<div><p></div>").status, "ERROR")

    def test_privacy(self):
        self.assertNotIn("181374", repr(parse(HTML)))

    def test_never_verified(self):
        self.assertFalse(parse(HTML).session_verified)

    def test_never_booking_ready(self):
        self.assertFalse(parse(HTML).is_booking_ready)


    def test_bug004_format_prefix(self):
        name = "(IV)\u6e2c\u8a66\u96fb\u5f71"
        result = parse(HTML.replace("Example Movie", name))
        self.assertEqual(result.status, "CANDIDATE_COMPLETE")
        self.assertEqual(dict(result.values)["MOVIE_NAME"], name)

    def test_bug004_inline_text(self):
        html = HTML.replace(
            "Example Movie",
            "(\u6578\u4f4d)\u6e2c<span>\u8a66</span>\u96fb\u5f71",
        )
        self.assertEqual(
            dict(parse(html).values)["MOVIE_NAME"],
            "(\u6578\u4f4d)\u6e2c\u8a66\u96fb\u5f71",
        )

    def test_bug004_breadcrumb_and_english_ignored(self):
        html = HTML.replace(
            "<form>",
            '<form><ol class="breadcrumb"><li class="text-primary">'
            '\u9078\u64c7\u5ea7\u4f4d</li></ol>',
        )
        result = parse(html)
        self.assertEqual(result.status, "CANDIDATE_COMPLETE")
        self.assertEqual(dict(result.values)["MOVIE_NAME"], "Example Movie")

    def test_bug004_wrong_column(self):
        html = HTML.replace("col-sm-9 col-lg-7 col-md-6 col-xs-9", "other")
        self.assertEqual(parse(html).status, "INCOMPLETE")

    def test_bug004_inactive_tab(self):
        html = HTML.replace("tab-pane active", "tab-pane")
        self.assertEqual(parse(html).status, "INCOMPLETE")

    def test_bug004_wrong_tab(self):
        html = HTML.replace('id="pill-1"', 'id="pill-2"')
        self.assertEqual(parse(html).status, "INCOMPLETE")

    def test_bug004_hidden_movie_card(self):
        html = HTML.replace(
            'class="listing-item mb-20"',
            'class="listing-item mb-20" aria-hidden="true"',
        )
        self.assertEqual(parse(html).status, "INCOMPLETE")

    def test_bug004_duplicate_same_movie(self):
        html = HTML.replace("</strong>", "</strong><strong>Example Movie</strong>")
        self.assertEqual(parse(html).status, "AMBIGUOUS")

    def test_bug004_details_with_strong(self):
        html = HTML.replace("08:15</p>", "<strong>08:15</strong></p>")
        result = parse(html)
        self.assertEqual(result.status, "CANDIDATE_COMPLETE")
        self.assertEqual(dict(result.values)["SHOWTIME"], "08:15")

    def test_bug004_ui_heading_in_movie_card(self):
        html = HTML.replace("Example Movie", "\u9078\u64c7\u5ea7\u4f4d")
        result = parse(html)
        self.assertEqual(result.status, "INCOMPLETE")
        self.assertFalse(result.session_verified)
        self.assertFalse(result.is_booking_ready)


if __name__ == "__main__":
    unittest.main()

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
<div class="col-lg-8 col-sm-6">
<div class="text-center">
<h2 class="title">Example Movie</h2>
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
        self.assertEqual(PARSER_VERSION, "1.0.0")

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
            '<h2 class="title">Example Movie</h2>', ""
        )
        self.assertEqual(parse(html).status, "INCOMPLETE")

    def test_duplicate_movie(self):
        html = HTML.replace(
            "</h2>", '</h2><h2 class="title">Other Movie</h2>'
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
        html = HTML.replace('<h2 class="title">', '<h2 class="title" hidden>')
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


if __name__ == "__main__":
    unittest.main()

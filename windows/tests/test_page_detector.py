import unittest

from windows.core.seat_model import SeatSource

from windows.browser.page_detector import (
    DETECTOR_VERSION,
    PageType,
    PageDetectionResult,
    PageDetector,
)


class PageDetectorTests(unittest.TestCase):

    def setUp(self):

        self.vieshow_home = (
            "https://www.vscinemas.com.tw/"
        )

        self.showtimes_home = (
            "https://www.showtimes.com.tw/"
        )

        self.vieshow_seats = (
            "https://sales.vscinemas.com.tw"
            "/VieShowTicketT2/Home/SelectSeats"
        )

        self.showtimes_seats = (
            "https://www.showtimes.com.tw"
            "/ticketing/cart/selectSeats"
        )

        self.voucher_seats = (
            "https://sales.vscinemas.com.tw"
            "/VoucherTicketing/SelectSeats.aspx"
        )

    def assert_page(
        self,
        url,
        page_type,
        source=None,
        expected_source=None
    ):

        result = PageDetector.detect(
            url,
            expected_source=expected_source
        )

        self.assertEqual(
            result.page_type,
            page_type
        )

        self.assertEqual(
            result.source,
            source
        )

        self.assertEqual(
            result.is_seat_page_candidate,
            page_type == PageType.SEAT_PAGE_CANDIDATE
        )

        return result

    # ========================================
    # Basic configuration
    # ========================================

    def test_01_detector_version(self):
        self.assertEqual(DETECTOR_VERSION, "1.0.2")

    def test_02_allowed_hosts(self):
        self.assertEqual(
            PageDetector.ALLOWED_HOSTS,
            {
                "www.vscinemas.com.tw": SeatSource.VIESHOW,
                "sales.vscinemas.com.tw": SeatSource.VIESHOW,
                "www.showtimes.com.tw": SeatSource.SHOWTIMES,
            }
        )

    def test_03_supported_seat_pages(self):
        self.assertEqual(
            len(PageDetector.SEAT_PAGE_PATHS),
            3
        )

    def test_04_page_types_and_default_result(self):
        self.assertEqual(len(PageType), 8)

        result = PageDetectionResult()

        self.assertEqual(
            result.page_type,
            PageType.UNKNOWN
        )

        self.assertFalse(
            result.is_seat_page_candidate
        )

    # ========================================
    # Official cinema pages
    # ========================================

    def test_05_vieshow_home(self):
        self.assert_page(
            self.vieshow_home,
            PageType.CINEMA_HOME,
            SeatSource.VIESHOW
        )

    def test_06_showtimes_home(self):
        self.assert_page(
            self.showtimes_home,
            PageType.CINEMA_HOME,
            SeatSource.SHOWTIMES
        )

    def test_07_vieshow_seat_page(self):
        self.assert_page(
            self.vieshow_seats,
            PageType.SEAT_PAGE_CANDIDATE,
            SeatSource.VIESHOW
        )

    def test_08_showtimes_seat_page(self):
        self.assert_page(
            self.showtimes_seats,
            PageType.SEAT_PAGE_CANDIDATE,
            SeatSource.SHOWTIMES
        )

    def test_09_voucher_page_unsupported(self):
        self.assert_page(
            self.voucher_seats,
            PageType.UNSUPPORTED_BOOKING_PAGE,
            SeatSource.VIESHOW
        )

    def test_10_vieshow_other_page(self):
        self.assert_page(
            "https://sales.vscinemas.com.tw/login",
            PageType.CINEMA_OTHER,
            SeatSource.VIESHOW
        )

    def test_11_showtimes_other_page(self):
        self.assert_page(
            "https://www.showtimes.com.tw/login",
            PageType.CINEMA_OTHER,
            SeatSource.SHOWTIMES
        )

    def test_12_query_string(self):
        self.assert_page(
            self.vieshow_seats + "?test=123",
            PageType.SEAT_PAGE_CANDIDATE,
            SeatSource.VIESHOW
        )

    def test_13_fragment(self):
        self.assert_page(
            self.showtimes_seats + "#test",
            PageType.SEAT_PAGE_CANDIDATE,
            SeatSource.SHOWTIMES
        )

    def test_14_uppercase_host_and_default_port(self):
        self.assert_page(
            "https://SALES.VSCINEMAS.COM.TW:443"
            "/VieShowTicketT2/Home/SelectSeats",
            PageType.SEAT_PAGE_CANDIDATE,
            SeatSource.VIESHOW
        )

    # ========================================
    # Source consistency
    # ========================================

    def test_15_expected_vieshow(self):
        self.assert_page(
            self.vieshow_seats,
            PageType.SEAT_PAGE_CANDIDATE,
            SeatSource.VIESHOW,
            SeatSource.VIESHOW
        )

    def test_16_expected_showtimes(self):
        self.assert_page(
            self.showtimes_seats,
            PageType.SEAT_PAGE_CANDIDATE,
            SeatSource.SHOWTIMES,
            SeatSource.SHOWTIMES
        )

    def test_17_vieshow_task_on_showtimes(self):
        self.assert_page(
            self.showtimes_seats,
            PageType.SOURCE_MISMATCH,
            SeatSource.SHOWTIMES,
            SeatSource.VIESHOW
        )

    def test_18_showtimes_task_on_vieshow(self):
        self.assert_page(
            self.vieshow_seats,
            PageType.SOURCE_MISMATCH,
            SeatSource.VIESHOW,
            SeatSource.SHOWTIMES
        )

    def test_19_mock_source_rejected(self):
        self.assert_page(
            self.vieshow_seats,
            PageType.SOURCE_MISMATCH,
            SeatSource.VIESHOW,
            SeatSource.MOCK
        )

    def test_20_string_source_rejected(self):
        self.assert_page(
            self.vieshow_seats,
            PageType.SOURCE_MISMATCH,
            SeatSource.VIESHOW,
            "VIESHOW"
        )

    # ========================================
    # Untrusted domains
    # ========================================

    def test_21_unrelated_domain(self):
        self.assert_page(
            "https://example.com/",
            PageType.UNSUPPORTED_SOURCE
        )

    def test_22_vieshow_suffix_spoof(self):
        self.assert_page(
            "https://sales.vscinemas.com.tw.example.com"
            "/VieShowTicketT2/Home/SelectSeats",
            PageType.UNSUPPORTED_SOURCE
        )

    def test_23_showtimes_suffix_spoof(self):
        self.assert_page(
            "https://www.showtimes.com.tw.example.com"
            "/ticketing/cart/selectSeats",
            PageType.UNSUPPORTED_SOURCE
        )

    def test_24_vieshow_prefix_spoof(self):
        self.assert_page(
            "https://fake-vscinemas.com.tw/",
            PageType.UNSUPPORTED_SOURCE
        )

    def test_25_unlisted_subdomain(self):
        self.assert_page(
            "https://unknown.vscinemas.com.tw/",
            PageType.UNSUPPORTED_SOURCE
        )

    def test_26_unlisted_root_domain(self):
        self.assert_page(
            "https://showtimes.com.tw/",
            PageType.UNSUPPORTED_SOURCE
        )

    def test_27_trailing_dot_host(self):
        self.assert_page(
            "https://www.showtimes.com.tw./",
            PageType.UNSUPPORTED_SOURCE
        )

    def test_28_ip_address(self):
        self.assert_page(
            "https://127.0.0.1/",
            PageType.UNSUPPORTED_SOURCE
        )

    # ========================================
    # Invalid URL formats
    # ========================================

    def test_29_empty_or_non_string_url(self):
        for url in ("", None, 123, True):
            with self.subTest(url=url):
                self.assert_page(
                    url,
                    PageType.INVALID_URL
                )

    def test_30_http_rejected(self):
        self.assert_page(
            "http://www.showtimes.com.tw/",
            PageType.INVALID_URL
        )

    def test_31_other_schemes_rejected(self):
        for url in (
            "file:///test.html",
            "javascript:alert(1)",
            "data:text/html,test",
            "ftp://www.showtimes.com.tw/"
        ):
            with self.subTest(url=url):
                self.assert_page(
                    url,
                    PageType.INVALID_URL
                )

    def test_32_credentials_rejected(self):
        for url in (
            "https://user:pass@www.showtimes.com.tw/",
            "https://www.showtimes.com.tw@example.com/"
        ):
            with self.subTest(url=url):
                self.assert_page(
                    url,
                    PageType.INVALID_URL
                )

    def test_33_invalid_ports(self):
        for port in ("8080", "invalid", "65536"):
            with self.subTest(port=port):
                self.assert_page(
                    "https://www.showtimes.com.tw:"
                    + port + "/",
                    PageType.INVALID_URL
                )

    def test_34_whitespace_rejected(self):
        for url in (
            " " + self.vieshow_seats,
            self.showtimes_seats + " ",
            self.showtimes_seats + "?q=hello world"
        ):
            with self.subTest(url=url):
                self.assert_page(
                    url,
                    PageType.INVALID_URL
                )

    def test_35_control_characters_rejected(self):
        for character in (
            "\n", "\r", "\t", "\x00", "\x7f"
        ):
            with self.subTest(character=repr(character)):
                self.assert_page(
                    self.vieshow_seats + character,
                    PageType.INVALID_URL
                )

    def test_36_backslash_or_malformed_url(self):
        for url in (
            "https://www.showtimes.com.tw\\@example.com/",
            "https://[invalid/",
            "https:///ticketing/cart/selectSeats"
        ):
            with self.subTest(url=url):
                self.assert_page(
                    url,
                    PageType.INVALID_URL
                )

    # ========================================
    # Strict path and privacy
    # ========================================

    def test_37_wrong_path_case(self):
        self.assert_page(
            self.showtimes_seats.replace(
                "selectSeats",
                "selectseats"
            ),
            PageType.CINEMA_OTHER,
            SeatSource.SHOWTIMES
        )

    def test_38_modified_path(self):
        for suffix in ("/", "Extra", "/other"):
            with self.subTest(suffix=suffix):
                self.assert_page(
                    self.vieshow_seats + suffix,
                    PageType.CINEMA_OTHER,
                    SeatSource.VIESHOW
                )

    def test_39_wrong_host_or_encoded_path(self):
        self.assert_page(
            "https://www.vscinemas.com.tw"
            "/VieShowTicketT2/Home/SelectSeats",
            PageType.CINEMA_OTHER,
            SeatSource.VIESHOW
        )

        self.assert_page(
            self.showtimes_seats.replace(
                "selectSeats",
                "%73electSeats"
            ),
            PageType.CINEMA_OTHER,
            SeatSource.SHOWTIMES
        )

    def test_40_result_privacy(self):
        result = PageDetector.detect(
            self.vieshow_seats
            + "?token=SECRET_TOKEN"
            + "#SECRET_FRAGMENT"
        )

        self.assertTrue(
            result.is_seat_page_candidate
        )

        self.assertEqual(
            result.origin,
            "https://sales.vscinemas.com.tw"
        )

        for output in (
            repr(result),
            str(result.summary())
        ):
            self.assertNotIn("SECRET_TOKEN", output)
            self.assertNotIn("SECRET_FRAGMENT", output)




    # LiveTicketT2 compatibility (v1.0.2)

    def test_41_live_ticket_seat_page(self):

        self.assert_page(
            "https://sales.vscinemas.com.tw"
            "/LiveTicketT2/Home/SelectSeats",
            PageType.SEAT_PAGE_CANDIDATE,
            SeatSource.VIESHOW,
            SeatSource.VIESHOW
        )

    def test_42_live_ticket_query_and_fragment(self):

        result = self.assert_page(
            "https://sales.vscinemas.com.tw"
            "/LiveTicketT2/Home/SelectSeats"
            "?token=TEST_PRIVATE_TOKEN"
            "#TEST_PRIVATE_FRAGMENT",
            PageType.SEAT_PAGE_CANDIDATE,
            SeatSource.VIESHOW
        )

        self.assertEqual(
            result.origin,
            "https://sales.vscinemas.com.tw"
        )

        for output in (
            repr(result),
            str(result.summary())
        ):
            self.assertNotIn(
                "TEST_PRIVATE_TOKEN", output
            )
            self.assertNotIn(
                "TEST_PRIVATE_FRAGMENT", output
            )

    def test_43_live_ticket_wrong_source(self):

        self.assert_page(
            "https://sales.vscinemas.com.tw"
            "/LiveTicketT2/Home/SelectSeats",
            PageType.SOURCE_MISMATCH,
            SeatSource.VIESHOW,
            SeatSource.SHOWTIMES
        )

    def test_44_live_ticket_wrong_official_host(self):

        self.assert_page(
            "https://www.vscinemas.com.tw"
            "/LiveTicketT2/Home/SelectSeats",
            PageType.CINEMA_OTHER,
            SeatSource.VIESHOW
        )

    def test_45_live_ticket_spoofed_host(self):

        self.assert_page(
            "https://sales.vscinemas.com.tw.example.com"
            "/LiveTicketT2/Home/SelectSeats",
            PageType.UNSUPPORTED_SOURCE
        )

    def test_46_live_ticket_insecure_url(self):

        self.assert_page(
            "http://sales.vscinemas.com.tw"
            "/LiveTicketT2/Home/SelectSeats",
            PageType.INVALID_URL
        )

    def test_47_live_ticket_modified_path(self):

        base = (
            "https://sales.vscinemas.com.tw"
            "/LiveTicketT2/Home/SelectSeats"
        )

        for url in (
            base + "/",
            base + "Extra",
            base + "/other",
            base.replace("SelectSeats", "selectSeats"),
            base.replace("SelectSeats", "%53electSeats"),
            base.replace("LiveTicketT2", "OtherTicketT2"),
        ):
            with self.subTest(url=url):
                self.assert_page(
                    url,
                    PageType.CINEMA_OTHER,
                    SeatSource.VIESHOW
                )

    def test_48_live_ticket_invalid_credentials(self):

        self.assert_page(
            "https://user:pass@sales.vscinemas.com.tw"
            "/LiveTicketT2/Home/SelectSeats",
            PageType.INVALID_URL
        )

    def test_49_live_ticket_invalid_port(self):

        self.assert_page(
            "https://sales.vscinemas.com.tw:8080"
            "/LiveTicketT2/Home/SelectSeats",
            PageType.INVALID_URL
        )

    def test_50_live_ticket_default_https_port(self):

        self.assert_page(
            "https://SALES.VSCINEMAS.COM.TW:443"
            "/LiveTicketT2/Home/SelectSeats",
            PageType.SEAT_PAGE_CANDIDATE,
            SeatSource.VIESHOW
        )

if __name__ == "__main__":
    unittest.main(verbosity=2)

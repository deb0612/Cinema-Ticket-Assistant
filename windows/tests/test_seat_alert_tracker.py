"""Offline alert decisions using synthetic, timestamped public preview fixtures."""
from dataclasses import replace
from datetime import timedelta
from unittest import TestCase, main
from unittest.mock import patch

from windows.core.seat_alert_tracker import (
    SEAT_ALERT_VERSION, SeatAlertPolicy, SeatAlertTracker,
    NONE, PREFERRED, FALLBACK, UNAVAILABLE,
)
from windows.core.seat_preference_analyzer import SeatPreference, CENTER_COLUMNS, STRICT
from windows.tests.test_seat_preference_analyzer import layout
from windows.tests.test_vieshow_public_seat_preview import seat
from windows.tests.test_vieshow_public_seat_layout import EMPTY_CELL


def row(*blue, codes=("A01","A02","A03","A04","A05","A06")):
    return "".join(seat(code,"info" if code in blue else "danger") for code in codes)


class TestSeatAlerts(TestCase):
    def setUp(self):
        self.initial = layout(row("A01","A02","A03","A04"))
        self.now = self.initial.snapshot.server_time
        self.identity = self.initial.snapshot.identity

    def tracker(self, count=2, adjacent=True, preference=None, **kwargs):
        p = SeatAlertPolicy(self.identity, count, adjacent, preference or SeatPreference(), **kwargs)
        return SeatAlertTracker(p)

    def sample(self, *blue, t=60):
        new = layout(row(*blue))
        return replace(new,snapshot=replace(new.snapshot,server_time=self.now+timedelta(seconds=t)))

    def evaluate(self, tracker, src=None, t=0, **kwargs):
        args = dict(now=self.now+timedelta(seconds=t),context_ok=True,get_confirmed=True)
        args.update(kwargs)
        return tracker.evaluate(self.initial if src is None else src, **args)

    def test_version(self):
        self.assertEqual(SEAT_ALERT_VERSION,"1.0.0")

    def test_baseline_match_alert(self):
        a = self.evaluate(self.tracker())
        self.assertEqual(a.event,"BASELINE_MATCH")
        self.assertEqual(a.match_tier,PREFERRED)
        self.assertTrue(a.alert_due)
        self.assertTrue(a.sound_requested)
        self.assertTrue(a.notification_requested)
        self.assertEqual(a.group_window_count,3)
        self.assertEqual(a.example_seat_ids,("A01","A02"))

    def test_baseline_no_match(self):
        a = self.evaluate(self.tracker(),self.sample("A01",t=0))
        self.assertEqual((a.event,a.match_tier),("NO_MATCH",NONE))
        self.assertFalse(a.alert_due)

    def test_repeated_snapshot_no_alert(self):
        x = self.tracker()
        self.evaluate(x)
        a = self.evaluate(x,t=1)
        self.assertEqual(a.event,"STALE_FUTURE_OR_REPEATED")
        self.assertFalse(a.alert_due)
        self.assertEqual(x.last_server_time,self.now)

    def test_fresh_same_groups_no_repeat_alert(self):
        x=self.tracker()
        self.evaluate(x)
        a=self.evaluate(x,self.sample("A01","A02","A03","A04"),t=60)
        self.assertEqual(a.event,"UNCHANGED")
        self.assertFalse(a.alert_due)

    def test_same_count_new_group_detected(self):
        x=self.tracker()
        self.evaluate(x,self.sample("A01","A02",t=0))
        a=self.evaluate(x,self.sample("A03","A04"),t=60)
        self.assertEqual(a.event,"NEW_MATCH_CANDIDATE")
        self.assertTrue(a.alert_due)
        self.assertEqual(a.example_seat_ids,("A03","A04"))

    def test_same_count_new_match_threshold(self):
        x=self.tracker()
        self.evaluate(x,self.sample("A01","A03",t=0))
        a=self.evaluate(x,self.sample("A02","A03"),t=60)
        self.assertEqual(a.event,"MATCH_APPEARED")
        self.assertTrue(a.alert_due)

    def test_lost_match_then_reappears(self):
        x=self.tracker()
        self.evaluate(x)
        lost=self.evaluate(x,self.sample("A01",t=60),t=60)
        self.assertEqual(lost.event,"MATCH_LOST")
        self.assertFalse(lost.alert_due)
        got=self.evaluate(x,self.sample("A01","A02",t=120),t=120)
        self.assertEqual(got.event,"MATCH_APPEARED")
        self.assertTrue(got.alert_due)

    def test_nonadjacent_count_without_group_windows(self):
        x=self.tracker(adjacent=False)
        a=self.evaluate(x,self.sample("A01","A03",t=0))
        self.assertEqual(a.event,"BASELINE_MATCH")
        self.assertIsNone(a.group_window_count)
        self.assertEqual(a.example_seat_ids,("A01","A03"))

    def test_adjacent_requires_actual_candidate_window(self):
        a=self.evaluate(self.tracker(),self.sample("A01","A03",t=0))
        self.assertEqual(a.match_tier,NONE)
        self.assertEqual(a.group_window_count,0)

    def test_single_ticket_needs_no_group(self):
        a=self.evaluate(self.tracker(count=1),self.sample("A01",t=0))
        self.assertIsNone(a.group_window_count)
        self.assertEqual(a.example_seat_ids,("A01",))

    def test_nonadjacent_distinct_seats_count(self):
        a=self.evaluate(self.tracker(count=4,adjacent=False),
                        self.sample("A01","A02","A03",t=0))
        self.assertFalse(a.alert_due)
        self.assertEqual(a.eligible_candidate_count,3)

    def test_new_nonadjacent_candidate_example(self):
        x=self.tracker(adjacent=False)
        self.evaluate(x,self.sample("A01","A02",t=0))
        a=self.evaluate(x,self.sample("A01","A04",t=60),t=60)
        self.assertEqual(a.event,"NEW_MATCH_CANDIDATE")
        self.assertIn("A04",a.example_seat_ids)

    def test_preferred_upgrade_same_count(self):
        p=SeatPreference(column_zone=CENTER_COLUMNS)
        x=self.tracker(preference=p)
        a=self.evaluate(x,self.sample("A01","A02",t=0))
        self.assertEqual(a.match_tier,FALLBACK)
        b=self.evaluate(x,self.sample("A03","A04",t=60),t=60)
        self.assertEqual(b.event,"PREFERRED_MATCH_APPEARED")
        self.assertEqual(b.match_tier,PREFERRED)
        self.assertTrue(b.alert_due)

    def test_new_fallback_ignored_while_preferred_exists(self):
        p=SeatPreference(column_zone=CENTER_COLUMNS)
        x=self.tracker(preference=p)
        self.evaluate(x,self.sample("A03","A04",t=0))
        a=self.evaluate(x,self.sample("A01","A02","A03","A04",t=60),t=60)
        self.assertEqual(a.event,"UNCHANGED")
        self.assertFalse(a.alert_due)

    def test_existing_fallback_downgrade_no_repeat(self):
        p=SeatPreference(column_zone=CENTER_COLUMNS)
        x=self.tracker(preference=p)
        self.evaluate(x,self.sample("A01","A02","A03","A04",t=0))
        a=self.evaluate(x,self.sample("A01","A02",t=60),t=60)
        self.assertEqual(a.event,"MATCH_DOWNGRADED")
        self.assertFalse(a.alert_due)

    def test_new_fallback_at_downgrade_alerts(self):
        p=SeatPreference(column_zone=CENTER_COLUMNS)
        x=self.tracker(preference=p)
        self.evaluate(x,self.sample("A03","A04",t=0))
        a=self.evaluate(x,self.sample("A05","A06",t=60),t=60)
        self.assertEqual(a.event,"NEW_MATCH_CANDIDATE")
        self.assertEqual(a.match_tier,FALLBACK)

    def test_strict_preference_no_fallback_alert(self):
        p=SeatPreference(column_zone=CENTER_COLUMNS,zone_mode=STRICT)
        a=self.evaluate(self.tracker(preference=p),self.sample("A01","A02",t=0))
        self.assertFalse(a.alert_due)
        self.assertEqual(a.eligible_candidate_count,0)

    def test_explicit_row_never_broadened(self):
        p=SeatPreference(allowed_rows=("A",))
        src=layout(row("A01"),row("B01","B02",codes=("B01","B02")))
        a=self.evaluate(self.tracker(preference=p),src)
        self.assertFalse(a.alert_due)
        self.assertEqual(a.eligible_candidate_count,1)

    def test_sound_disabled(self):
        a=self.evaluate(self.tracker(sound_enabled=False))
        self.assertTrue(a.alert_due)
        self.assertFalse(a.sound_requested)
        self.assertTrue(a.notification_requested)

    def test_notifications_disabled(self):
        a=self.evaluate(self.tracker(notification_enabled=False))
        self.assertTrue(a.sound_requested)
        self.assertFalse(a.notification_requested)

    def test_all_channels_disabled(self):
        a=self.evaluate(self.tracker(sound_enabled=False,notification_enabled=False))
        self.assertTrue(a.alert_due)
        self.assertFalse(a.sound_requested)
        self.assertFalse(a.notification_requested)

    def test_context_failure_closes_tracker(self):
        x=self.tracker()
        a=self.evaluate(x,context_ok=False)
        self.assertEqual(a.event,"CONTEXT_OR_GET_UNCONFIRMED")
        self.assertTrue(x.closed)
        self.assertEqual(self.evaluate(x).event,"TRACKER_CLOSED")

    def test_get_unconfirmed_closes_tracker(self):
        x=self.tracker()
        a=self.evaluate(x,get_confirmed=False)
        self.assertFalse(a.alert_due)
        self.assertTrue(x.closed)

    def test_invalid_context_truthy_is_not_confirmation(self):
        x=self.tracker()
        self.assertFalse(self.evaluate(x,context_ok=1).alert_due)
        self.assertTrue(x.closed)

    def test_other_session_rejected(self):
        x=self.tracker()
        bad=replace(self.initial,snapshot=replace(self.initial.snapshot,identity=replace(self.identity,session_id="494675")))
        self.assertEqual(self.evaluate(x,bad).event,"SCREENING_MISMATCH")
        self.assertTrue(x.closed)

    def test_same_time_wrong_hall_rejected(self):
        x=self.tracker()
        bad=replace(self.initial,snapshot=replace(self.initial.snapshot,identity=replace(self.identity,hall="Other")))
        self.assertEqual(self.evaluate(x,bad).event,"SCREENING_MISMATCH")

    def test_stale_snapshot_then_fresh(self):
        x=self.tracker()
        a=self.evaluate(x,t=121)
        self.assertEqual(a.event,"STALE_FUTURE_OR_REPEATED")
        self.assertFalse(x.closed)
        b=self.evaluate(x,self.sample("A01","A02",t=122),t=122)
        self.assertEqual(b.event,"BASELINE_MATCH")

    def test_future_snapshot_rejected(self):
        x=self.tracker()
        a=self.evaluate(x,self.sample("A01","A02",t=60),t=59)
        self.assertEqual(a.event,"STALE_FUTURE_OR_REPEATED")
        self.assertIsNone(x.last_server_time)

    def test_older_snapshot_does_not_erase_baseline(self):
        x=self.tracker()
        self.evaluate(x,self.sample("A01","A02",t=60),t=60)
        a=self.evaluate(x,self.initial,t=61)
        self.assertEqual(a.event,"STALE_FUTURE_OR_REPEATED")
        b=self.evaluate(x,self.sample("A01","A02",t=120),t=120)
        self.assertEqual(b.event,"UNCHANGED")

    def test_screening_expiration(self):
        x=self.tracker()
        a=self.evaluate(x,now=self.identity.showtime)
        self.assertEqual(a.event,"SCREENING_EXPIRED")
        self.assertTrue(x.closed)

    def test_invalid_clock_closes(self):
        x=self.tracker()
        self.assertEqual(self.evaluate(x,now=self.now.replace(tzinfo=None)).event,"INVALID_CLOCK")

    def test_invalid_layout_closes(self):
        x=self.tracker()
        a=x.evaluate(None,now=self.now,context_ok=True,get_confirmed=True)
        self.assertEqual(a.event,"INVALID_LAYOUT")
        self.assertTrue(x.closed)

    def test_analysis_error_closes(self):
        x=self.tracker()
        with patch("windows.core.seat_alert_tracker.analyze_seat_preference",side_effect=ValueError):
            a=self.evaluate(x)
        self.assertEqual(a.event,"CANDIDATE_ANALYSIS_REJECTED")
        self.assertTrue(x.closed)

    def test_version_mismatch_closes(self):
        x=self.tracker()
        with patch("windows.core.seat_alert_tracker.SEAT_GROUP_VERSION","2.0.0"):
            self.assertEqual(self.evaluate(x).event,"UNSUPPORTED_ANALYZER_VERSION")

    def test_no_booking_or_availability_claim(self):
        a=self.evaluate(self.tracker())
        self.assertFalse(a.availability_confirmed)
        self.assertFalse(a.adjacency_confirmed)
        self.assertFalse(a.booking_ready)

    def test_unavailable_does_not_imply_zero_count(self):
        a=self.evaluate(self.tracker(),context_ok=False)
        self.assertEqual(a.match_tier,UNAVAILABLE)
        self.assertIsNone(a.eligible_candidate_count)

    def test_no_expected_identity_invalid(self):
        with self.assertRaises(ValueError):
            SeatAlertPolicy(None,2,True,SeatPreference())

    def test_invalid_policy_options(self):
        for count in (0,5,True,2.0):
            with self.subTest(count=count), self.assertRaises(ValueError):
                self.tracker(count=count)
        with self.assertRaises(ValueError):
            self.tracker(adjacent="yes")

    def test_gap_group_not_falsely_alerted(self):
        src=layout(seat("A01","info")+EMPTY_CELL+seat("A02","info"))
        a=self.evaluate(self.tracker(),src)
        self.assertFalse(a.alert_due)
        self.assertEqual(a.group_window_count,0)


if __name__=="__main__":
    main(verbosity=2)

"""Read-only notification decisions for independently bound public previews.

No I/O or alert delivery takes place here. A caller must supply an independently
selected expected screening, a current context, and confirmation of the
ordinary public GET. The tracker never books, reserves, confirms availability,
or changes the refresh interval. Repeated/stale snapshots cannot trigger alerts.
"""
from dataclasses import dataclass
from datetime import datetime
import re

from windows.browser.vieshow_public_seat_preview import (
    PreviewIdentity, PreviewSnapshot, is_new_fresh_snapshot,
)
from windows.browser.vieshow_public_seat_layout import SeatLayout
from windows.core.seat_preference_analyzer import (
    SEAT_PREFERENCE_VERSION, SeatPreference, analyze_seat_preference,
)
from windows.core.seat_group_analyzer import SEAT_GROUP_VERSION, analyze_seat_groups

SEAT_ALERT_VERSION = "1.0.0"
MAX_SNAPSHOT_AGE_SECONDS = 120
NONE = "NONE"
PREFERRED = "PREFERRED"
FALLBACK = "FALLBACK"
UNAVAILABLE = "UNAVAILABLE"

_ALERT_EVENTS = frozenset((
    "BASELINE_MATCH", "MATCH_APPEARED", "PREFERRED_MATCH_APPEARED", "NEW_MATCH_CANDIDATE",
))


@dataclass(frozen=True)
class SeatAlertPolicy:
    # This must originate from independent selection provenance, never from
    # the observed layout that is being evaluated.
    expected_identity: PreviewIdentity
    ticket_count: int
    require_adjacent: bool
    preference: SeatPreference
    sound_enabled: bool = True
    notification_enabled: bool = True

    def __post_init__(self):
        i = self.expected_identity
        if (not isinstance(i, PreviewIdentity)
                or not all(isinstance(v, str) and re.fullmatch(r"[0-9]{1,12}", v)
                           for v in (i.cinema_code, i.session_id))
                or not all(isinstance(v, str) and v.strip() for v in (i.movie, i.cinema, i.hall))
                or not isinstance(i.showtime, datetime) or i.showtime.utcoffset() is None):
            raise ValueError("An independently selected exact screening is required")
        if type(self.ticket_count) is not int or not 1 <= self.ticket_count <= 4:
            raise ValueError("Invalid ticket count")
        if not all(type(v) is bool for v in (
                self.require_adjacent, self.sound_enabled, self.notification_enabled)):
            raise ValueError("Invalid alert options")
        if not isinstance(self.preference, SeatPreference):
            raise ValueError("Invalid seat preference")


@dataclass(frozen=True)
class SeatAlertDecision:
    event: str
    match_tier: str = UNAVAILABLE
    # These are descriptive counts, not availability, capacity, or guaranteed
    # purchases. Overlapping candidate group windows are not independent.
    eligible_candidate_count: int | None = None
    preferred_candidate_count: int | None = None
    group_window_count: int | None = None
    example_seat_ids: tuple[str, ...] = ()
    alert_due: bool = False
    sound_requested: bool = False
    notification_requested: bool = False

    @property
    def availability_confirmed(self):
        return False

    @property
    def adjacency_confirmed(self):
        return False

    @property
    def booking_ready(self):
        return False


def _key(ids):
    # Canonical key: the same seats in reverse table order are not new.
    return tuple(sorted(ids))


def _single_ids(items):
    return frozenset((p.cell.seat_id,) for p in items)


class SeatAlertTracker:
    """Track relevant candidate changes, independently of total seat count.

    A fresh accepted snapshot may emit at most one decision. The first match
    alerts; later alerts require a gained match, an upgrade to preferred, or
    new relevant candidate evidence in the currently selected tier. Unchanged
    groups and already-existing fallback groups do not retrigger. A lost match
    may legitimately reappear later. Disabled output channels stay disabled.
    Context/identity/provenance failures close this tracker; create a new one
    only after establishing independent selection again.
    """
    def __init__(self, policy):
        if not isinstance(policy, SeatAlertPolicy):
            raise ValueError("Invalid alert policy")
        self.policy = policy
        self.last_server_time = None
        self._tier = NONE
        self._preferred_keys = frozenset()
        self._eligible_keys = frozenset()
        self._closed = False

    @property
    def closed(self):
        return self._closed

    def _close(self, event):
        self._closed = True
        return SeatAlertDecision(event)

    def evaluate(self, layout, *, now, context_ok, get_confirmed):
        if self._closed:
            return SeatAlertDecision("TRACKER_CLOSED")
        if context_ok is not True or get_confirmed is not True:
            return self._close("CONTEXT_OR_GET_UNCONFIRMED")
        if not isinstance(layout, SeatLayout) or not isinstance(layout.snapshot, PreviewSnapshot):
            return self._close("INVALID_LAYOUT")
        snap = layout.snapshot
        if snap.identity != self.policy.expected_identity:
            return self._close("SCREENING_MISMATCH")
        try:
            if not isinstance(now, datetime) or now.utcoffset() is None:
                return self._close("INVALID_CLOCK")
            if now >= self.policy.expected_identity.showtime:
                return self._close("SCREENING_EXPIRED")
            if not is_new_fresh_snapshot(
                snap, now=now, previous_server_time=self.last_server_time,
                max_age_seconds=MAX_SNAPSHOT_AGE_SECONDS,
            ):
                # Keep previous valid comparison evidence, without accepting
                # this snapshot or rearming a baseline notification.
                return SeatAlertDecision("STALE_FUTURE_OR_REPEATED")
        except (TypeError, ValueError, OverflowError, AttributeError):
            return self._close("INVALID_TIMESTAMP")

        if SEAT_PREFERENCE_VERSION != "1.0.0" or SEAT_GROUP_VERSION != "1.0.0":
            return self._close("UNSUPPORTED_ANALYZER_VERSION")

        policy = self.policy
        try:
            pref = analyze_seat_preference(layout, policy.preference)
            eligible = pref.candidates
            preferred = pref.preferred
            requested = policy.ticket_count
            group_count = None
            if policy.require_adjacent and requested > 1:
                groups = analyze_seat_groups(pref, requested)
                group_count = groups.count
                preferred_keys = frozenset(_key(g.seat_ids) for g in groups.preferred_groups)
                eligible_keys = preferred_keys | frozenset(_key(g.seat_ids) for g in groups.fallback_groups)
                tier = (PREFERRED if groups.preferred_groups else
                        FALLBACK if groups.fallback_groups else NONE)
                options = (groups.preferred_groups if tier == PREFERRED else
                           groups.fallback_groups if tier == FALLBACK else ())
            else:
                # Non-adjacent requests use distinct eligible seats, not
                # overlapping windows or a fabricated contiguous group.
                preferred_keys = _single_ids(preferred)
                eligible_keys = _single_ids(eligible)
                tier = (PREFERRED if len(preferred) >= requested else
                        FALLBACK if len(eligible) >= requested else NONE)
                options = preferred if tier == PREFERRED else eligible if tier == FALLBACK else ()

            new_keys = (preferred_keys - self._preferred_keys if tier == PREFERRED
                        else eligible_keys - self._eligible_keys if tier == FALLBACK
                        else frozenset())
            if tier == NONE:
                event = "MATCH_LOST" if self._tier != NONE else "NO_MATCH"
            elif self.last_server_time is None:
                event = "BASELINE_MATCH"
            elif self._tier == NONE:
                event = "MATCH_APPEARED"
            elif self._tier == FALLBACK and tier == PREFERRED:
                event = "PREFERRED_MATCH_APPEARED"
            elif new_keys:
                event = "NEW_MATCH_CANDIDATE"
            elif self._tier == PREFERRED and tier == FALLBACK:
                event = "MATCH_DOWNGRADED"
            else:
                event = "UNCHANGED"

            example = ()
            if options:
                if group_count is not None:
                    chosen = next((g for g in options if _key(g.seat_ids) in new_keys), options[0])
                    example = chosen.seat_ids
                else:
                    # Include one newly relevant seat in the illustrative
                    # example where possible; then fill with prioritized
                    # distinct seats. No seat selection is performed.
                    first = next((p for p in options if (p.cell.seat_id,) in new_keys), None)
                    selected = ([first] if first is not None else [])
                    selected.extend(p for p in options if p is not first)
                    example = tuple(p.cell.seat_id for p in selected[:requested])

            alert = event in _ALERT_EVENTS
            decision = SeatAlertDecision(
                event, tier, len(eligible), len(preferred), group_count, example, alert,
                alert and policy.sound_enabled, alert and policy.notification_enabled,
            )
        except (TypeError, ValueError, OverflowError, AttributeError):
            return self._close("CANDIDATE_ANALYSIS_REJECTED")

        self.last_server_time = snap.server_time
        self._tier = tier
        self._preferred_keys = preferred_keys
        self._eligible_keys = eligible_keys
        return decision

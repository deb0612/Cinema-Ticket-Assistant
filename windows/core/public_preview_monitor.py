"""Bounded, single-flight polling policy for the public preview (no I/O)."""
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import json
import re
from urllib.parse import parse_qsl, urlsplit
import unicodedata

from windows.browser.vieshow_public_seat_preview import (
    PreviewIdentity, PreviewSnapshot, is_new_fresh_snapshot, preview_url_identity,
)

PUBLIC_MONITOR_VERSION = "1.4.2"
PUBLIC_CATALOG_URL = "https://www.vscinemas.com.tw/vsweb/film/index.aspx"
PUBLIC_COMING_URL = "https://www.vscinemas.com.tw/vsweb/film/coming.aspx"
MIN_INTERVAL_SECONDS = 60  # Persistent task settings unchanged.
MIN_WINDOW_INTERVAL_SECONDS = 5  # Explicit, current-window override.
MAX_INTERVAL_SECONDS = 600
MAX_DURATION_HOURS = 6
REQUEST_TIMEOUT_SECONDS = 30


def film_detail_url(value):
    """Only accept public official film-detail pages; omit tracking/fragment."""
    if not isinstance(value, str) or len(value) > 2048:
        raise ValueError("Invalid film URL")
    u = urlsplit(value.strip())
    if (u.scheme != "https"
            or u.netloc.lower() not in ("www.vscinemas.com.tw", "vscinemas.com.tw")
            or u.path.lower() not in ("/vsweb/film/detail.aspx", "/film/detail.aspx")):
        raise ValueError("Use an official film-detail URL")
    pairs = parse_qsl(u.query, strict_parsing=True, keep_blank_values=True,
                      max_num_fields=20)
    ids = [v for k, v in pairs if k.lower() == "id"]
    if len(ids) != 1 or not re.fullmatch(r"[0-9]{1,12}", ids[0]):
        raise ValueError("Invalid film ID")
    if any(k.lower() != "id" and not k.lower().startswith("utm_")
           for k, _ in pairs):
        raise ValueError("Unrecognized film URL parameter")
    return "https://www.vscinemas.com.tw" + u.path + "?id=" + ids[0]


def catalog_page_allowed(url):
    """Only official public movie catalogs and movie-detail destinations."""
    if not isinstance(url, str) or len(url) > 2048:
        return False
    try:
        u = urlsplit(url)
        if (u.scheme != "https" or u.netloc.lower() not in
                ("www.vscinemas.com.tw", "vscinemas.com.tw")):
            return False
        path = u.path.lower()
        listings = ("/vsweb/film/index.aspx", "/vsweb/film/coming.aspx")
        details = ("/vsweb/film/detail.aspx", "/film/detail.aspx")
        if path not in listings + details:
            return False
        fields = {}
        for k, v in parse_qsl(u.query, strict_parsing=True, keep_blank_values=True,
                              max_num_fields=20):
            k = k.lower()
            if k in fields or (k not in ("id", "p") and not k.startswith("utm_")):
                return False
            fields[k] = v
        if "p" in fields and not re.fullmatch(r"[1-9][0-9]{0,3}", fields["p"]):
            return False
        if path in details:
            return re.fullmatch(r"[0-9]{1,12}", fields.get("id", "")) is not None
        return "id" not in fields
    except (ValueError, UnicodeError):
        return False


def saved_film_detail_url(value):
    """Return a safe canonical public detail URL, or empty for legacy data."""
    if not isinstance(value, str) or not catalog_page_allowed(value):
        return ""
    try:
        # Only the film ID identifies the source page; discard known catalog
        # pagination, campaign parameters and fragments, never booking data.
        u = urlsplit(value)
        film_id = next(v for k, v in parse_qsl(u.query) if k.lower() == "id")
        return film_detail_url("https://www.vscinemas.com.tw" + u.path + "?id=" + film_id)
    except (StopIteration, ValueError, UnicodeError):
        return ""


def catalog_popup_kind(url, user_initiated):
    if not user_initiated:
        return "BLOCK"
    if catalog_page_allowed(url):
        return "CATALOG"
    try:
        preview_url_identity(url)
        return "PREVIEW"
    except ValueError:
        # Some sites open a blank child before assigning its destination.
        # The child still has the original strict public-preview request gate.
        return "PREVIEW" if url in ("", "about:blank") else "BLOCK"


def task_fingerprint(task):
    return hashlib.sha256(json.dumps(
        task.to_dict(), ensure_ascii=False, sort_keys=True
    ).encode("utf-8")).hexdigest()


def _norm(value):
    if not isinstance(value, str):
        return ""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


@dataclass(frozen=True)
class PreviewPolicy:
    movie: str
    locations: tuple
    movie_date: str
    times: tuple
    interval: int
    duration: int
    ticket_count: int
    adjacent: bool
    sound: bool
    notification: bool
    expected_identity: PreviewIdentity | None = None
    source_url: str = ""
    seat_preference: str = "有位就買"

    @classmethod
    def from_task(cls, task):
        from windows.core.task_model import TaskStatus
        if getattr(task, "status", None) == TaskStatus.PRESALE.value:
            raise ValueError("Pre-sale plan has no verified screening")
        if task.cinema != "威秀影城":
            raise ValueError("Only VieShow public preview is supported")
        if not isinstance(task.alternative_locations, list) or not isinstance(
                task.alternative_showtimes, list):
            raise ValueError("Invalid task alternatives")
        locs = tuple(_norm(x) for x in
                     [task.preferred_location] + task.alternative_locations if _norm(x))
        times = tuple(x for x in
                      [task.preferred_showtime] + task.alternative_showtimes if x)
        if not _norm(task.movie_name) or not locs or not times:
            raise ValueError("Incomplete task")
        if not isinstance(task.movie_date, str) or date.fromisoformat(
                task.movie_date).isoformat() != task.movie_date:
            raise ValueError("Invalid task date")
        for value in times:
            if not isinstance(value, str) or not re.fullmatch(
                    r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
                raise ValueError("Invalid showtime")
        settings = task.monitoring
        interval = settings.interval_seconds
        duration = settings.duration_hours
        if type(interval) is not int or not MIN_INTERVAL_SECONDS <= interval <= MAX_INTERVAL_SECONDS:
            raise ValueError("Refresh interval must be 60-600 seconds")
        if type(duration) is not int or duration < 1:
            raise ValueError("Invalid monitoring duration")
        if type(task.ticket_count) is not int or not 1 <= task.ticket_count <= 4:
            raise ValueError("Invalid ticket count")
        return cls(_norm(task.movie_name), locs, task.movie_date, times,
                   interval, min(duration, MAX_DURATION_HOURS)*3600,
                   task.ticket_count, bool(settings.require_adjacent_seats),
                   bool(settings.sound_enabled), bool(settings.notification_enabled),
                   seat_preference=task.seat_preference)

    def matches(self, snapshot):
        if not isinstance(snapshot, PreviewSnapshot):
            return False
        i = snapshot.identity
        return ((self.expected_identity is None or i == self.expected_identity)
                and _norm(i.movie) == self.movie and _norm(i.cinema) in self.locations
                and i.showtime.strftime("%Y-%m-%d") == self.movie_date
                and i.showtime.strftime("%H:%M") in self.times)


def _measurement_post(url, method):
    # These POSTs are still blocked; they cannot affect preview gate state.
    # Never exempt unknown Google paths (including reCAPTCHA).
    if method != "POST":
        return False
    try:
        parts = urlsplit(url)
        if parts.scheme != "https":
            return False
        host = parts.netloc.lower()
        if host == "www.google-analytics.com":
            return True
        # Akamai mPulse sends performance beacons to HTTPS hex-id.akstat.io/.
        # https://techdocs.akamai.com/mpulse/docs/move-mpulse-from-the-origin-to-the-edge
        # Classify only the documented root endpoint as measurement; the caller
        # still BLOCKS the POST. Main-frame POSTs remain fatal, as do unknown
        # paths/hosts/methods. Never reset a previously blocked gate.
        if (re.fullmatch(r"[0-9a-f]{8}\.akstat\.io", host)
                and parts.path == "/" and not parts.fragment):
            return True
        return host == "www.google.com" and parts.path in (
            "/ccm/collect", "/g/collect",
        )
    except (TypeError, ValueError):
        return False


def _background_reason(url):
    # No query, fragment, cookie, body, client ID or session ID in diagnostics.
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if host in ("www.google.com", "www.google-analytics.com"):
            path = parts.path
            if re.fullmatch(r"/[A-Za-z_/-]{1,80}", path):
                return "UNKNOWN_BACKGROUND_REQUEST " + host + path
        return "UNKNOWN_BACKGROUND_REQUEST"
    except (TypeError, ValueError):
        return "UNKNOWN_BACKGROUND_REQUEST"


def draft_from_preview(snapshot, *, now):
    """Create an unsaved task only from a fresh, future public preview."""
    from windows.core.task_model import BookingTask
    if not is_new_fresh_snapshot(snapshot, now=now):
        raise ValueError("Stale or invalid public preview")
    identity = snapshot.identity
    if identity.showtime <= now or not all(
            _norm(v) for v in (identity.movie, identity.cinema, identity.hall)):
        raise ValueError("Invalid screening identity")
    task = BookingTask.create()
    task.movie_name = identity.movie
    task.preferred_location = identity.cinema
    task.movie_date = identity.showtime.strftime("%Y-%m-%d")
    task.preferred_showtime = identity.showtime.strftime("%H:%M")
    task.task_name = (identity.movie + " " + task.movie_date + " " + task.preferred_showtime)[:100]
    # Never save a booking endpoint or mark availability as confirmed.
    task.booking_url = ""
    PreviewPolicy.from_task(task)
    return task


def imported_task_policy(task, snapshot, *, draft_id, now):
    """Confirm the user-edited draft still describes exactly the selected screening."""
    expected = draft_from_preview(snapshot, now=now)
    if (task.task_id != draft_id
            or _norm(task.movie_name) != _norm(expected.movie_name)
            or _norm(task.preferred_location) != _norm(expected.preferred_location)
            or task.movie_date != expected.movie_date
            or task.preferred_showtime != expected.preferred_showtime
            or task.booking_url
            or task.alternative_locations
            or task.alternative_showtimes):
        raise ValueError("Imported screening changed")
    policy = PreviewPolicy.from_task(task)
    if not policy.matches(snapshot):
        raise ValueError("Imported screening mismatch")
    return policy


class RequestGate:
    """One window, one official destination; no forged headers or POST."""
    def __init__(self, mode, listing_url=None):
        if mode not in ("LISTING", "PREVIEW", "CATALOG"):
            raise ValueError("Invalid browser mode")
        self.mode = mode
        self.listing_url = film_detail_url(listing_url) if mode == "LISTING" else None
        self.ids = None
        self.last = None
        self.blocked = False
        self.block_reason = None
        self.measurement_blocked_count = 0

    def begin_refresh(self):
        if self.mode != "PREVIEW" or self.ids is None or self.blocked:
            return False
        self.last = None
        return True

    def allow(self, url, method, main_frame):
        if not main_frame:
            if self.mode == "CATALOG":
                try:
                    p = urlsplit(url)
                    if p.hostname == "sales.vscinemas.com.tw":
                        return False
                except ValueError:
                    return False
                # Permit usual public page resources and same public page data
                # requests; never allow unknown write-like requests.
                if method not in ("GET", "HEAD"):
                    return method == "POST" and catalog_page_allowed(url)
            if self.mode == "PREVIEW" and method not in ("GET", "HEAD"):
                if _measurement_post(url, method):
                    self.measurement_blocked_count += 1
                    return False
                self.blocked = True
                self.block_reason = self.block_reason or _background_reason(url)
                return False
            return True
        self.last = None
        if method != "GET":
            self.blocked = True
            self.block_reason = self.block_reason or "MAIN_FRAME_NOT_GET"
            return False
        try:
            if self.mode == "LISTING":
                if film_detail_url(url) != self.listing_url:
                    raise ValueError("Unexpected listing")
            elif self.mode == "CATALOG":
                if not catalog_page_allowed(url):
                    raise ValueError("Unexpected catalog page")
            else:
                ids = preview_url_identity(url)
                if self.ids is not None and self.ids != ids:
                    raise ValueError("Unexpected preview")
                self.ids = ids
                self.last = (ids, method)
        except (ValueError, UnicodeError):
            self.blocked = True
            self.block_reason = self.block_reason or "MAIN_FRAME_TARGET_REJECTED"
            return False
        return True

    def confirms(self, url):
        try:
            return (not self.blocked and self.mode == "PREVIEW" and
                    self.last == (preview_url_identity(url), "GET"))
        except ValueError:
            return False


class PreviewMonitor:
    def __init__(self, policy):
        self.policy = policy
        self.state = "IDLE"
        self.last = None
        self.next_due = None
        self.deadline = None
        self.request_started = None
        self._interval_override = None

    @property
    def interval(self):
        if self._interval_override is not None:
            return self._interval_override
        return self.policy.interval if self.policy is not None else None

    def configure_interval(self, seconds):
        """Change only the current preview window, before starting.
        Never change task identity, persistent settings or request gates.
        None restores the task's original interval.
        """
        if self.state != "IDLE" or self.policy is None:
            return False
        if seconds is not None and (
                type(seconds) is not int
                or not MIN_WINDOW_INTERVAL_SECONDS <= seconds <= MAX_INTERVAL_SECONDS):
            raise ValueError("Window interval must be 5-600 seconds")
        self._interval_override = seconds
        return True

    @property
    def running(self):
        return self.state == "RUNNING"

    @property
    def in_flight(self):
        return self.request_started is not None

    def stop(self, reason="USER_STOPPED"):
        self.state = "STOPPED"
        self.next_due = self.deadline = self.request_started = None
        return reason

    def start(self, snapshot, *, now, clock, context_ok, get_confirmed):
        if self.state != "IDLE":
            return "START_NOT_ALLOWED"
        if (self.policy is None or not context_ok or not get_confirmed or not self.policy.matches(snapshot)
                or not is_new_fresh_snapshot(snapshot, now=now)
                or now >= snapshot.identity.showtime):
            return self.stop("UNVERIFIED_OR_STALE_PREVIEW")
        self.last = snapshot
        self.state = "RUNNING"
        self.request_started = None
        self.deadline = clock + self.policy.duration
        self.next_due = clock + self.interval
        return "BASELINE"

    def pause(self):
        if not self.running:
            return "NOT_RUNNING"
        if self.in_flight:
            return "REFRESH_IN_FLIGHT"
        self.state = "PAUSED"
        self.request_started = None
        self.next_due = None
        return "PAUSED"

    def resume(self, *, now, clock, context_ok, get_confirmed):
        if self.state != "PAUSED":
            return "NOT_PAUSED"
        if (not context_ok or not get_confirmed or self.last is None
                or self.deadline is None or clock >= self.deadline
                or now >= self.last.identity.showtime):
            return self.stop("CONTEXT_EXPIRED_OR_CHANGED")
        self.state = "RUNNING"
        # Never send a burst after pause.
        self.next_due = clock + self.interval
        return "RESUMED"

    def tick(self, *, now, clock, context_ok):
        if not self.running:
            return None
        if (not context_ok or clock >= self.deadline
                or now >= self.last.identity.showtime):
            return self.stop("CONTEXT_EXPIRED_OR_CHANGED")
        if self.in_flight:
            if clock - self.request_started >= REQUEST_TIMEOUT_SECONDS:
                return self.stop("REFRESH_TIMEOUT")
            return None
        if clock >= self.next_due:
            self.request_started = clock
            return "REFRESH_DUE"
        return None

    def finish(self, snapshot, *, now, clock, context_ok, get_confirmed):
        if not self.running or not self.in_flight:
            return None
        old = self.last
        if (not context_ok or not get_confirmed or clock >= self.deadline
                or clock - self.request_started >= REQUEST_TIMEOUT_SECONDS
                or not self.policy.matches(snapshot) or snapshot.identity != old.identity
                or now >= old.identity.showtime
                or not is_new_fresh_snapshot(
                    snapshot, now=now, previous_server_time=old.server_time)
                or snapshot.total_visible_seats != old.total_visible_seats
                or snapshot.wheelchair != old.wheelchair
                or snapshot.empty_cells != old.empty_cells):
            return self.stop("INVALID_OR_STALE_REFRESH")
        self.request_started = None
        # Wait the full interval AFTER a completed, validated response.
        self.next_due = clock + self.interval
        self.last = snapshot
        before, after = old.non_sold_candidates, snapshot.non_sold_candidates
        return "CANDIDATE_INCREASE" if after > before else (
            "CANDIDATE_DECREASE" if after < before else "UNCHANGED"
        )

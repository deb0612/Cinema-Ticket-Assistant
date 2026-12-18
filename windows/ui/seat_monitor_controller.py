"""GUI-independent coordinator for explicitly started read-only captures."""
from time import monotonic
from windows.core.seat_monitor import (
    MonitorPolicy, MonitorState, MonitorUpdate, SeatMonitor, SeatObservation,
    POLL_TIMEOUT_SECONDS,
)

CONTROLLER_VERSION = "1.0.0"


def seat_observation(context, report, *, session_verified, now):
    if context is None or session_verified is not True:
        return None
    return SeatObservation(
        context_key=context.key, observed_at=now,
        session_verified=True, diagnostic_success=report.is_success is True,
        total=report.total_seats, available=report.available_seats,
        occupied=report.occupied_seats, reserved=report.reserved_seats,
        selected=report.selected_seats, disabled=report.disabled_seats,
        unknown=report.unknown_seats,
    )


class SeatMonitorController:
    def __init__(self, clock=monotonic):
        self.clock = clock
        self.monitor = SeatMonitor()
        self.kind = None
        self.request_id = None
        self.token = None
        self.key = None
        self._deadline = None
        self._baseline_started = None

    @property
    def active(self):
        return self.kind == "BASELINE" or self.monitor.state is MonitorState.RUNNING

    @property
    def paused(self):
        return self.monitor.state is MonitorState.PAUSED

    @property
    def awaiting_request(self):
        return self.kind is not None and self.request_id is None

    def owns(self, request_id):
        return self.request_id is not None and self.request_id == request_id

    def _clear_request(self):
        self.kind = None
        self.request_id = None
        self.token = None

    def _reset(self):
        self._clear_request()
        self.key = None
        self._deadline = None
        self._baseline_started = None

    def _context_ok(self, context, now):
        return (
            context is not None
            and context.key == self.key
            and context.remaining_seconds > 0
            and self._deadline is not None
            and now < self._deadline
        )

    def prepare(self, task, context):
        if self.active:
            return MonitorUpdate("ALREADY_RUNNING", self.monitor.state)
        if context is None or not (0 < context.remaining_seconds <= 600):
            return self.stop("SELECTION_REQUIRED")
        policy = MonitorPolicy.from_task(task)
        now = self.clock()
        self.monitor = SeatMonitor(policy)
        self._reset()
        self.key = context.key
        self._deadline = now + context.remaining_seconds
        self._baseline_started = now
        self.kind = "BASELINE"
        return MonitorUpdate("BASELINE_REQUESTED", self.monitor.state)

    def attach(self, request_id):
        if not self.awaiting_request or not isinstance(request_id, str) or not request_id:
            return False
        self.request_id = request_id
        return True

    def stop(self, reason="USER_STOPPED"):
        self._reset()
        return self.monitor.stop(reason)

    def pause(self):
        self._reset()
        return self.monitor.pause()

    def tick(self, context, *, busy=False):
        if not self.active:
            return None
        now = self.clock()
        if not self._context_ok(context, now):
            return self.stop("SESSION_WINDOW_EXPIRED_OR_CHANGED")
        if self.kind == "BASELINE":
            if now - self._baseline_started >= POLL_TIMEOUT_SECONDS:
                return self.stop("BASELINE_TIMEOUT")
            return None
        update = self.monitor.tick(now)
        if self.monitor.state is not MonitorState.RUNNING:
            self._reset()
            return update
        if self.kind == "POLL" and not self.monitor.in_flight:
            self._clear_request()
            return update
        if self.kind is not None or busy:
            return None
        token = self.monitor.begin_poll(now)
        if token is None:
            return None
        self.kind = "POLL"
        self.token = token
        return MonitorUpdate("POLL_DUE", self.monitor.state)

    def finish(self, request_id, observation, context, *, failure=None):
        if not self.owns(request_id):
            return None
        now = self.clock()
        kind, token = self.kind, self.token
        self._clear_request()
        if not self._context_ok(context, now):
            return self.stop("SESSION_WINDOW_EXPIRED_OR_CHANGED")
        if kind == "BASELINE":
            if (failure is not None or observation is None
                    or observation.context_key != self.key
                    or observation.observed_at < self._baseline_started):
                return self.stop("UNVERIFIED_BASELINE")
            update = self.monitor.start(
                observation, now=now,
                binding_remaining_seconds=min(
                    context.remaining_seconds, self._deadline - now,
                ),
            )
        elif failure is not None:
            update = self.monitor.fail_poll(token, now=now, reason=failure)
        elif observation is None:
            return self.stop("SESSION_NOT_VERIFIED")
        else:
            update = self.monitor.complete_poll(token, observation, now=now)
        if self.monitor.state is not MonitorState.RUNNING:
            self._reset()
        return update

from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from uuid import uuid4

MODEL_VERSION = "1.0.0"


class Cinema(str, Enum):
    VIESHOW = "威秀影城"
    SHOWTIMES = "秀泰影城"


class TaskStatus(str, Enum):
    PENDING = "等待監測"
    MONITORING = "監測中"
    PAUSED = "已暫停"
    MATCH_FOUND = "找到符合條件的座位"
    COMPLETED = "已完成"
    STOPPED = "已停止"
    ERROR = "發生錯誤"
    EXPIRED = "監測逾時"


class TaskPriority(str, Enum):
    HIGH = "高"
    NORMAL = "一般"
    LOW = "低"


class BonusPriority(str, Enum):
    HIGH = "特典優先"
    NORMAL = "一般"
    NONE = "不考慮特典"


def current_time():
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class MonitoringSettings:

    enabled: bool = False
    interval_seconds: int = 60
    duration_hours: int = 6

    require_adjacent_seats: bool = True

    sound_enabled: bool = True
    notification_enabled: bool = True

    stop_on_match: bool = True
    pause_on_rate_limit: bool = True
    pause_on_captcha: bool = True
    stop_after_purchase: bool = True


@dataclass
class BookingTask:

    task_id: str = field(
        default_factory=lambda: str(uuid4())
    )

    task_name: str = ""
    cinema: str = Cinema.VIESHOW.value
    movie_name: str = ""

    preferred_location: str = ""

    alternative_locations: list[str] = field(
        default_factory=list
    )

    movie_date: str = ""
    preferred_showtime: str = ""

    alternative_showtimes: list[str] = field(
        default_factory=list
    )

    ticket_type: str = "愛心票"
    ticket_count: int = 2

    seat_preference: str = "中間區域優先"

    bonus_priority: str = BonusPriority.NORMAL.value
    bonus_notes: str = ""

    sale_datetime: str = ""

    priority: str = TaskPriority.NORMAL.value
    status: str = TaskStatus.PENDING.value

    booking_url: str = ""
    notes: str = ""

    monitoring: MonitoringSettings = field(
        default_factory=MonitoringSettings
    )

    created_at: str = field(default_factory=current_time)
    updated_at: str = field(default_factory=current_time)

    def apply_cinema_defaults(self):

        if self.cinema == Cinema.VIESHOW.value:

            self.ticket_type = "愛心票"
            self.ticket_count = 2
            self.monitoring.require_adjacent_seats = True

        elif self.cinema == Cinema.SHOWTIMES.value:

            self.ticket_type = "全票"
            self.ticket_count = 1
            self.monitoring.require_adjacent_seats = False

    def touch(self):
        self.updated_at = current_time()

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):

        values = dict(data)

        monitoring_data = values.pop("monitoring", {})

        task = cls(**values)

        task.monitoring = MonitoringSettings(
            **monitoring_data
        )

        return task

    @classmethod
    def create(cls, cinema=Cinema.VIESHOW.value):

        task = cls(cinema=cinema)
        task.apply_cinema_defaults()

        return task


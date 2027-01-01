"""Ngày của Google: hạn mức miễn phí tính lại lúc nửa đêm giờ Thái Bình Dương."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("America/Los_Angeles")


def pacific(now): return now.astimezone(ZONE).date().isoformat()


def renew(now):
    """Lúc hạn mức được tính lại lần tới, theo giờ quốc tế: 15 giờ Việt Nam vào mùa đông, 14 giờ vào mùa hè."""
    d = now.astimezone(ZONE).date() + timedelta(days=1); return datetime(d.year, d.month, d.day, tzinfo=ZONE).astimezone(timezone.utc)

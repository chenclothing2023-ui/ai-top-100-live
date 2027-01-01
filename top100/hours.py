"""Ngày của Google (hạn mức miễn phí tính lại lúc nửa đêm giờ Thái Bình Dương) và giờ cập nhật mỗi ngày của bảng, theo giờ Việt Nam."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("America/Los_Angeles"); VN = timezone(timedelta(hours=7))


def pacific(now): return now.astimezone(ZONE).date().isoformat()


def renew(now):
    """Lúc hạn mức được tính lại lần tới, theo giờ quốc tế: 15 giờ Việt Nam vào mùa đông, 14 giờ vào mùa hè."""
    d = now.astimezone(ZONE).date() + timedelta(days=1); return datetime(d.year, d.month, d.day, tzinfo=ZONE).astimezone(timezone.utc)


def mark(now, daily):
    """Mốc cập nhật gần nhất đã tới, ví dụ 15:07 hôm nay hoặc hôm qua. Mỗi mốc chỉ cần đúng một lượt chạy xong."""
    v = now.astimezone(VN); h, m = map(int, daily.split(":")); d = v.replace(hour=h, minute=m, second=0, microsecond=0); return (d if d <= v else d - timedelta(days=1)).astimezone(timezone.utc)


def coming(now, daily): return mark(now, daily) + timedelta(days=1)

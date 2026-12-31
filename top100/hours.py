"""Ngày của Google và cách rải hạn mức trong ngày."""
from zoneinfo import ZoneInfo

PACIFIC = ZoneInfo("America/Los_Angeles")


def pacific(now): return now.astimezone(PACIFIC).date().isoformat() # hạn mức của Google tính lại lúc nửa đêm giờ Thái Bình Dương


def portion(per_run, per_day, used, now, least, push=1.3):
    """Phần được dùng trong lượt này: chia đều số còn lại của ngày cho các giờ còn lại, cho phép hơi trội vì có giờ GitHub bỏ lượt. Không chia thì vài giờ đầu ngày dùng hết, cả buổi sau không chấm được video nào. push: bảng chưa đủ 100 video thì cho dùng nhanh hơn."""
    p = now.astimezone(PACIFIC); hours = 24 - p.hour - p.minute / 60
    return int(min(per_run, max(least, push * max(0, per_day - used) / max(1, hours))))

"""Ngày của Google: hạn mức miễn phí tính lại lúc nửa đêm giờ Thái Bình Dương."""
from zoneinfo import ZoneInfo


def pacific(now): return now.astimezone(ZoneInfo("America/Los_Angeles")).date().isoformat()

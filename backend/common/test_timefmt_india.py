"""The PDF 'Generated' footer uses India time, not the server's UTC clock."""
from datetime import datetime, timezone as dt_timezone
from unittest import mock

from common import timefmt


def test_generated_stamp_is_india_time():
    utc_moment = datetime(2026, 12, 25, 8, 13, tzinfo=dt_timezone.utc)  # 8:13 AM UTC is 1:43 PM in India
    with mock.patch('common.timefmt.timezone.now', return_value=utc_moment):
        assert timefmt.generated_stamp() == '25 Dec 2026 1:43 PM'


def test_academic_date_turns_over_at_india_midnight():
    utc_moment = datetime(2026, 12, 24, 19, 0, tzinfo=dt_timezone.utc)  # 12:30 AM on 25 Dec in India
    with mock.patch('common.timefmt.timezone.now', return_value=utc_moment):
        assert timefmt.academic_now().date().isoformat() == '2026-12-25'

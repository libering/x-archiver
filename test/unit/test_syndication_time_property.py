"""Property test for syndication timestamp conversion."""

from datetime import UTC, datetime

from hypothesis import given, settings
from hypothesis import strategies as st

from x_archiver.backends.syndication_mapper import to_fxembed_time

_MIN = datetime(2006, 3, 21)
_MAX = datetime(2100, 1, 1)


# Feature: login-free-timeline, Property 7: Syndication timestamp round trip
# **Validates: Requirements 8.4**
@settings(max_examples=200)
@given(st.datetimes(min_value=_MIN, max_value=_MAX).map(lambda d: d.replace(microsecond=0)))
def test_syndication_timestamp_round_trip(naive: datetime) -> None:
    instant = naive.replace(tzinfo=UTC)
    iso = instant.strftime("%Y-%m-%dT%H:%M:%S.000Z")

    created_at, created_timestamp = to_fxembed_time(iso)

    parsed = datetime.strptime(created_at, "%a %b %d %H:%M:%S +0000 %Y").replace(
        tzinfo=UTC
    )
    assert parsed == instant
    assert created_timestamp == int(instant.timestamp())

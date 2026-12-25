"""Property test for the syndication token shape (R8.3)."""

import re

from hypothesis import given, settings
from hypothesis import strategies as st

from x_archiver.backends.syndication_client import syndication_token

_TOKEN_RE = re.compile(r"[1-9a-z]+")


# Feature: login-free-timeline, Property 5: Syndication token shape
# **Validates: Requirements 8.3**
@settings(max_examples=200)
@given(tweet_id=st.integers(min_value=1, max_value=2**63 - 1))
def test_syndication_token_shape_and_determinism(tweet_id: int) -> None:
    token = syndication_token(str(tweet_id))
    assert token
    assert _TOKEN_RE.fullmatch(token)
    assert syndication_token(str(tweet_id)) == token

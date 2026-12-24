"""Transport for the public syndication Tweet endpoint (R8)."""

import math

import httpx

from x_archiver.backends.fxembed_client import USER_AGENT
from x_archiver.backends.syndication_mapper import map_syndication_tweet
from x_archiver.errors import ApiFailureError
from x_archiver.models import Tweet

SYNDICATION_URL = "https://cdn.syndication.twimg.com/tweet-result"

_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"
_MAX_FRACTION_DIGITS = 12


def _to_base36(value: float) -> str:
    """Base-36 text of a non-negative float; Python has no float toString(36)."""
    integer = int(value)
    fraction = value - integer
    int_digits = ""
    while integer > 0:
        integer, rem = divmod(integer, 36)
        int_digits = _DIGITS[rem] + int_digits
    out = int_digits or "0"
    frac_digits = ""
    for _ in range(_MAX_FRACTION_DIGITS):
        if fraction <= 0:
            break
        fraction *= 36
        digit = int(fraction)
        frac_digits += _DIGITS[digit]
        fraction -= digit
    return out + "." + frac_digits if frac_digits else out


def syndication_token(tweet_id: str) -> str:
    """Public embed token: ``(id / 1e15) * pi`` in base 36, zeros and ``.`` removed."""
    text = _to_base36((int(tweet_id) / 1e15) * math.pi)
    return text.replace("0", "").replace(".", "")


class SyndicationClient:
    """Fetch one Tweet from the public syndication endpoint (R8.3, R8.7)."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        """Use ``client`` if given (tests inject a mock transport)."""
        self._client = client if client is not None else httpx.Client(timeout=30.0)

    def fetch_tweet(self, tweet_id: str) -> Tweet:
        """Return the mapped Tweet, or raise ``ApiFailureError`` on any failure."""
        params = {"id": tweet_id, "token": syndication_token(tweet_id)}
        try:
            response = self._client.get(
                SYNDICATION_URL, params=params, headers={"User-Agent": USER_AGENT}
            )
        except httpx.HTTPError as error:
            raise ApiFailureError(
                f"syndication request failed for {tweet_id}: {error!r}"
            ) from error
        if not response.is_success:
            raise ApiFailureError(f"syndication HTTP {response.status_code} for {tweet_id}")
        if not response.content.strip():
            raise ApiFailureError(f"syndication returned an empty body for {tweet_id}")
        try:
            payload = response.json()
        except ValueError as error:
            raise ApiFailureError(f"syndication returned a non-JSON body for {tweet_id}") from error
        if not isinstance(payload, dict):
            raise ApiFailureError(f"syndication returned a non-object body for {tweet_id}")
        if payload.get("__typename") == "TweetTombstone":
            raise ApiFailureError(f"syndication returned a tombstone for {tweet_id}")
        return map_syndication_tweet(payload)

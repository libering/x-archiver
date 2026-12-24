"""Mapping from a twscrape tweet OBJECT onto the stable ``Tweet`` model.

This module isolates the HIGH-RISK, schema-driven translation of a twscrape
``Tweet`` object into the project's ``Tweet`` dataclass, keeping it separate from
the enhanced backend's transport/rate-limiting concerns so the uncertain mapping
lives in exactly one unit-testable place (mirrors the FxEmbed mapper split).

twscrape returns OBJECTS accessed via attributes (``obj.rawContent``,
``obj.likeCount``), NOT dicts, so every field is read with ``getattr`` defensively
and a safe default. The attribute names, types, and the risk deltas handled below
come from the twscrape package introspected in Task 15.1 and the schema-reference
fixture ``test/spike-samples/twscrape-tweet.json`` (a SCHEMA REFERENCE, not a live
capture).

Risk deltas vs the FxEmbed schema (documented at each site):

1. Photos: twscrape photo ``url`` has NO ``?name=orig``. Unlike FxEmbed's R7.1
   verbatim rule (which applied to FxEmbed URLs), we append ``?name=orig`` here to
   request the original resolution. twscrape exposes NO width/height on photos, so
   ``Photo.width`` / ``Photo.height`` are set to ``0`` (the model requires ints;
   ``0`` is the "unknown" sentinel).
2. Videos: twscrape gives a multi-bitrate ``variants[]`` array, but our ``Video``
   model wants a SINGLE direct mp4 url. We pick the highest-bitrate variant whose
   ``contentType == "video/mp4"``. ``duration`` is in MILLISECONDS -> divided by
   1000.0 for our float seconds. ``type == "video"``, ``format == "video/mp4"``.
3. ``animated[]`` -> ``Video`` with ``type == "gif"`` (``videoUrl`` -> ``url``,
   ``thumbnailUrl`` -> ``thumbnail_url``, ``duration`` ``None``).
4. No ``is_note_tweet`` flag exists on the twscrape object -> defaults to ``False``
   (``rawContent`` already resolves the full note text).

This mapper accepts an OBJECT (not a dict); tests may pass a ``SimpleNamespace``
stand-in exposing the same attributes.
"""

from typing import Any

from x_archiver.models import Media, Photo, Tweet, User, Video

# Sentinel for photo dimensions twscrape does not provide (risk delta 1). The
# model requires ints, so 0 marks "unknown resolution" without a schema change.
_UNKNOWN_DIMENSION = 0
# twscrape photo urls lack ?name=orig; this query requests the original file.
_ORIG_QUERY = "?name=orig"


def map_twscrape_tweet(obj: Any) -> Tweet:
    """Map a twscrape ``Tweet`` object onto our ``Tweet`` dataclass (R5.1, R5.2).

    All access is defensive ``getattr`` so a partially populated object (or a
    test stand-in) never raises on a missing attribute. ``created_at`` is the
    stringified ``date`` and ``created_timestamp`` its epoch seconds. ``quotedTweet``
    is retained as ``quote_raw`` and ``card`` as ``poll_raw`` (R8.3 placeholders).
    """
    date = getattr(obj, "date", None)
    return Tweet(
        id=str(getattr(obj, "id_str", None) or getattr(obj, "id", "")),
        url=getattr(obj, "url", "") or "",
        text=getattr(obj, "rawContent", "") or "",
        created_at=str(date) if date is not None else "",
        created_timestamp=int(date.timestamp()) if date is not None else 0,
        author=_map_user(getattr(obj, "user", None)),
        lang=getattr(obj, "lang", None),
        source=getattr(obj, "sourceLabel", None) or getattr(obj, "source", None),
        replying_to=getattr(obj, "inReplyToScreenName", None),
        replying_to_status=getattr(obj, "inReplyToTweetIdStr", None),
        is_note_tweet=False,  # risk delta 4: twscrape has no such flag.
        likes=getattr(obj, "likeCount", 0) or 0,
        retweets=getattr(obj, "retweetCount", 0) or 0,
        replies=getattr(obj, "replyCount", 0) or 0,
        views=getattr(obj, "viewCount", None),
        bookmarks=getattr(obj, "bookmarkedCount", 0) or 0,
        quotes=getattr(obj, "quoteCount", 0) or 0,
        possibly_sensitive=getattr(obj, "possibly_sensitive", False) or False,
        media=_map_media(getattr(obj, "media", None)),
        quote_raw=_raw_of(getattr(obj, "quotedTweet", None)),
        poll_raw=_raw_of(getattr(obj, "card", None)),
        fetch_source="twscrape",  # R9.4: provenance of the enhanced backend.
    )


def _map_user(obj: Any) -> User:
    """Map a twscrape ``User`` object onto our ``User`` (R5.1).

    twscrape uses ``friendsCount`` for the following count and ``created`` (a
    datetime) for the join date; ``verified`` OR the ``blue`` badge marks a
    verified account. Missing attributes default so a sparse object still maps.
    A ``None`` user yields an empty-string placeholder rather than raising.
    """
    if obj is None:
        return User(screen_name="", name="")
    created = getattr(obj, "created", None)
    return User(
        screen_name=getattr(obj, "username", "") or "",
        name=getattr(obj, "displayname", "") or "",
        id=str(getattr(obj, "id_str", None) or getattr(obj, "id", "")) or None,
        followers=getattr(obj, "followersCount", None),
        following=getattr(obj, "friendsCount", None),
        tweets=getattr(obj, "statusesCount", None),
        media_count=getattr(obj, "mediaCount", None),
        description=getattr(obj, "rawDescription", None),
        location=getattr(obj, "location", None),
        joined=str(created) if created is not None else None,
        protected=getattr(obj, "protected", False) or False,
        verified=bool(getattr(obj, "verified", False) or getattr(obj, "blue", False)),
        avatar_url=getattr(obj, "profileImageUrl", None),
        banner_url=getattr(obj, "profileBannerUrl", None),
    )


def _map_media(obj: Any) -> Media | None:
    """Map a twscrape ``media`` object onto ``Media`` (risk deltas 1-3).

    Returns ``None`` when the tweet carries no media. ``photos`` and ``videos``
    (plus ``animated`` GIFs folded into videos) are mapped for the MVP; the raw
    ``all`` / ``external`` / ``mosaic`` FxEmbed placeholders have no twscrape
    equivalent and stay ``None``.
    """
    if obj is None:
        return None
    photos = [_map_photo(p) for p in getattr(obj, "photos", None) or []]
    videos = [_map_video(v) for v in getattr(obj, "videos", None) or []]
    videos += [_map_animated(a) for a in getattr(obj, "animated", None) or []]
    if not photos and not videos:
        return None
    return Media(photos=photos, videos=videos)


def _map_photo(obj: Any) -> Photo:
    """Map a twscrape ``MediaPhoto`` onto ``Photo`` (risk delta 1).

    twscrape gives a bare media url with NO ``?name=orig`` and NO width/height,
    so ``?name=orig`` is appended to request the original file (only when not
    already present) and the dimensions fall back to the unknown sentinel ``0``.
    """
    url = getattr(obj, "url", "") or ""
    return Photo(
        type="photo",
        url=_ensure_orig(url),
        width=_UNKNOWN_DIMENSION,
        height=_UNKNOWN_DIMENSION,
    )


def _map_video(obj: Any) -> Video:
    """Map a twscrape ``MediaVideo`` onto ``Video`` (risk delta 2).

    Collapses the multi-bitrate ``variants[]`` ladder to the single highest-
    bitrate ``video/mp4`` variant our model expects, and converts ``duration``
    from twscrape MILLISECONDS to our float seconds.
    """
    duration_ms = getattr(obj, "duration", None)
    return Video(
        type="video",
        url=_best_mp4_variant_url(getattr(obj, "variants", None) or []),
        thumbnail_url=getattr(obj, "thumbnailUrl", "") or "",
        width=_UNKNOWN_DIMENSION,
        height=_UNKNOWN_DIMENSION,
        format="video/mp4",
        duration=(duration_ms / 1000.0) if duration_ms is not None else None,
    )


def _map_animated(obj: Any) -> Video:
    """Map a twscrape ``MediaAnimated`` (GIF) onto ``Video`` (risk delta 3).

    Animated GIFs expose only ``videoUrl`` + ``thumbnailUrl`` (no variants and
    no duration), and are represented as a ``Video`` with ``type == "gif"``.
    """
    return Video(
        type="gif",
        url=getattr(obj, "videoUrl", "") or "",
        thumbnail_url=getattr(obj, "thumbnailUrl", "") or "",
        width=_UNKNOWN_DIMENSION,
        height=_UNKNOWN_DIMENSION,
        format="video/mp4",
        duration=None,
    )


def _best_mp4_variant_url(variants: list[Any]) -> str:
    """Return the URL of the highest-bitrate ``video/mp4`` variant (risk delta 2).

    Variants may be twscrape objects (attribute access) or plain dicts (the
    schema-reference fixture / test stand-ins), so both shapes are read via a
    small accessor. Non-mp4 variants (e.g. HLS ``m3u8``) are ignored; if none is
    an mp4 the URL of the highest-bitrate variant of any type is used as a last
    resort, and an empty variant list yields an empty string.
    """
    if not variants:
        return ""
    mp4 = [v for v in variants if _attr(v, "contentType") == "video/mp4"]
    pool = mp4 or list(variants)
    best = max(pool, key=lambda v: _attr(v, "bitrate", 0) or 0)
    return _attr(best, "url", "") or ""


def _ensure_orig(url: str) -> str:
    """Append ``?name=orig`` to a twscrape photo url if it lacks a query (delta 1)."""
    if not url or "name=orig" in url or "?" in url:
        return url
    return f"{url}{_ORIG_QUERY}"


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    """Read ``name`` from either an object (attribute) or a dict (key).

    twscrape variants are objects at runtime but plain dicts in the fixture and
    in tests; this keeps ``_best_mp4_variant_url`` working against both.
    """
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _raw_of(obj: Any) -> dict | None:
    """Serialize a nested twscrape object to a raw dict placeholder (R8.3).

    ``quotedTweet`` / ``card`` are retained without full processing. twscrape
    objects expose ``.dict()``; a plain dict passes through; anything else (or
    ``None``) yields ``None`` so the placeholder stays JSON-serializable.
    """
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj
    to_dict = getattr(obj, "dict", None)
    if callable(to_dict):
        try:
            return to_dict()
        except Exception:  # noqa: BLE001 - placeholder only; never fail the map.
            return None
    return None

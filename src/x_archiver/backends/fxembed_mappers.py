"""Shared, schema-version-agnostic FxEmbed sub-object mappers (DRY).

These low-level mappers translate the ``author`` and ``media`` sub-objects of an
FxEmbed response onto the stable data models. They are shared by BOTH the legacy
``APITweet`` mapper (``fxembed_backend.map_api_tweet``) and the v2 thread element
mapper (``fxembed_thread.map_v2_status``), because the ``author`` and ``media``
sub-objects keep the same shape across the legacy and v2 FxEmbed schema versions.

They live in their own leaf module — depending only on ``models`` — so the two
tweet-level mappers can each import them without importing each other. That keeps
the dependency graph acyclic (``fxembed_backend`` and ``fxembed_thread`` both
depend on this module; neither depends on the other for these helpers), which is
why this module exists as a dedicated Separation-of-Concerns boundary rather than
one mapper reaching into the other.

Field names and shapes are taken verbatim from the live-verified fixtures in
``test/spike-samples/`` and ``fxembed-schema.md`` — not from assumptions.
"""

from typing import Any

from x_archiver.models import Article, Media, Photo, UnavailableTweet, User, Video


def map_author(raw: dict[str, Any]) -> User:
    """Map a raw ``APIAuthor`` dict onto a ``User`` (R8.2).

    Verification is a nested ``{ verified, type }`` object in the live schema,
    so ``verified`` is read from there. The richer profile counts are optional
    because a tweet-embedded author carries fewer fields than the
    ``/:screen_name`` profile endpoint. ``tweets`` (statuses count) is absent
    from the tweet author fixture, so it is read defensively and left ``None``
    when missing.
    """
    verification = raw.get("verification") or {}
    return User(
        screen_name=raw["screen_name"],
        name=raw["name"],
        id=raw.get("id"),
        followers=raw.get("followers"),
        following=raw.get("following"),
        tweets=raw.get("tweets"),
        media_count=raw.get("media_count"),
        description=raw.get("description"),
        location=raw.get("location"),
        joined=raw.get("joined"),
        protected=raw.get("protected", False),
        verified=verification.get("verified", False),
        avatar_url=raw.get("avatar_url"),
        banner_url=raw.get("banner_url"),
    )


def map_media(raw: dict[str, Any] | None) -> Media | None:
    """Map a raw ``media`` object onto ``Media`` (R7.1, R8.3).

    Reads only ``photos`` and ``videos`` for the MVP; ``all`` / ``external`` /
    ``mosaic`` are retained verbatim as raw placeholders without full processing
    (R8.3). Returns ``None`` when the tweet has no ``media`` key or an empty
    ``media`` object (v2 exposes an empty ``{}`` for media-less tweets).
    """
    if not raw:
        return None
    return Media(
        photos=[_map_photo(p) for p in raw.get("photos", [])],
        videos=[_map_video(v) for v in raw.get("videos", [])],
        all_raw=raw.get("all"),
        external_raw=raw.get("external"),
        mosaic_raw=raw.get("mosaic"),
    )


def _map_photo(raw: dict[str, Any]) -> Photo:
    """Map a raw ``APIPhoto`` onto ``Photo`` (R7.1).

    ``url`` is stored verbatim — it already carries ``?name=orig`` — so the
    downloader must never re-append ``:orig`` or ``?name=orig``.
    """
    return Photo(
        type=raw["type"],
        url=raw["url"],
        width=raw["width"],
        height=raw["height"],
    )


def _map_video(raw: dict[str, Any]) -> Video:
    """Map a raw ``APIVideo`` onto ``Video`` (R7.2, R7.3).

    ``url`` is treated as the single direct mp4 link recorded for the video; it
    is stored verbatim and never downloaded (R7.2, R7.3).

    Task 13.1 captured a real video tweet (``test/spike-samples/video-tweet.json``)
    and confirmed the live object ALSO carries multi-bitrate ``formats``,
    ``variants`` and a ``publisher`` key that this MVP does not model. Those keys
    are intentionally left unmapped: only the top-level ``url`` field is read, so
    the extra keys are tolerated and ignored without error (R7.2 needs the single
    URL only, not a bitrate ladder). ``type`` is ``"video"`` or ``"gif"``.
    """
    return Video(
        type=raw["type"],
        url=raw["url"],
        thumbnail_url=raw["thumbnail_url"],
        width=raw["width"],
        height=raw["height"],
        format=raw["format"],
        duration=raw.get("duration"),
    )


def map_quote_media(quote: dict[str, Any] | None) -> Media | None:
    """Map the media of a quoted tweet (``quote.media``) onto ``Media``.

    A quoted tweet carries its photos/videos under its own ``media`` object, in
    the same shape as a normal tweet, so the existing mapper is reused. Returns
    ``None`` when there is no quote or the quoted tweet has no media.
    """
    if not quote:
        return None
    return map_media(quote.get("media"))


def map_card_image(card: dict[str, Any] | None) -> Photo | None:
    """Map a link card's preview image (``card.image``) onto a ``Photo``.

    The card image is a scaled preview (for example 800x419), not an original, and
    its URL has no ``?name=orig``. Returns ``None`` when there is no card or the
    card carries no image.
    """
    image = (card or {}).get("image")
    if not image or not image.get("url"):
        return None
    return Photo(
        type="photo",
        url=image["url"],
        width=image.get("width", 0),
        height=image.get("height", 0),
    )


def map_article(raw: dict[str, Any] | None) -> Article | None:
    """Map a tweet's ``article`` (an X Article) onto ``Article``.

    ``text`` joins the text of the blocks that have any; the many ``atomic`` blocks
    (embedded media, tweets, dividers) have no text, so it is only a readable
    approximation and the complete ``content`` is kept untouched in ``content_raw``.
    The cover image is mapped as a ``Photo`` so it is downloaded like any other.
    """
    if not raw:
        return None
    content = raw.get("content")
    blocks = (content or {}).get("blocks") or []
    texts = [b["text"].strip() for b in blocks if b.get("text", "").strip()]
    return Article(
        id=raw.get("id"),
        title=raw.get("title") or "",
        preview_text=raw.get("preview_text") or "",
        created_at=raw.get("created_at"),
        modified_at=raw.get("modified_at"),
        text="\n\n".join(texts),
        cover_image=_map_article_cover(raw.get("cover_media")),
        content_raw=content,
    )


def _map_article_cover(cover: dict[str, Any] | None) -> Photo | None:
    """Map ``cover_media.media_info`` onto a ``Photo`` (original-size image)."""
    info = (cover or {}).get("media_info") or {}
    url = info.get("original_img_url")
    if not url:
        return None
    return Photo(
        type="photo",
        url=url,
        width=info.get("original_img_width", 0),
        height=info.get("original_img_height", 0),
    )


def is_tombstone(obj: Any) -> bool:
    """True for an FxEmbed tombstone: a placeholder for a tweet it cannot show."""
    return isinstance(obj, dict) and obj.get("type") == "tombstone"


def map_unavailable(tombstone: dict[str, Any]) -> UnavailableTweet:
    """Record a tombstone as an ``UnavailableTweet`` (it has no text or author)."""
    return UnavailableTweet(
        id=tombstone.get("id"),
        url=tombstone.get("url"),
        reason=tombstone.get("reason") or "unknown",
        message=tombstone.get("message") or "",
    )

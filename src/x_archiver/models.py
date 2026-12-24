"""Data models for the FxEmbed-verified X (Twitter) schema.

These dataclasses are the interface-first contract of the project (R8.4): they
are defined before any concrete backend so mapping code and writers depend on a
stable shape. They model the live-verified FxEmbed schema documented in
``test/spike-samples/fxembed-schema.md``.

MVP scope fully models photos and videos. The ``quote`` / ``poll`` /
``external`` / ``mosaic`` / ``all`` structures are retained as raw placeholder
fields without full processing (R8.3), isolating future work to a single spot.

The design block specifies these fields with ``Optional[...]``; here they use
the equivalent PEP 604 ``X | None`` union so the module passes the project's
ruff/flake8 gate without a custom naming or up-rule exception (design naming
decision; requires-python >= 3.11 guarantees the syntax).
"""

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Photo:
    """A single image attached to a tweet.

    ``url`` already carries ``?name=orig`` in the FxEmbed response, so it must
    be downloaded verbatim and never re-appended with ``:orig`` (R7.1).
    """

    type: str  # 'photo'
    url: str
    width: int
    height: int


@dataclass
class Video:
    """A single video or GIF attached to a tweet.

    ``url`` is a SINGLE direct mp4 link; the FxEmbed schema exposes no
    multi-bitrate formats array, so callers must not expect one (R7.2, R7.3).
    """

    type: str  # 'video' | 'gif'
    url: str
    thumbnail_url: str
    width: int
    height: int
    format: str  # usually 'video/mp4'
    duration: float | None = None


@dataclass
class Media:
    """Media container grouping the photos and videos of a tweet.

    ``all_raw`` / ``external_raw`` / ``mosaic_raw`` retain the corresponding
    raw FxEmbed structures untouched for a future phase (R8.3).
    """

    photos: list[Photo] = field(default_factory=list)
    videos: list[Video] = field(default_factory=list)
    # MVP placeholders retained without full processing (R8.3).
    all_raw: list | None = None
    external_raw: dict | None = None
    mosaic_raw: dict | None = None


@dataclass
class User:
    """An X account. Only ``screen_name`` and ``name`` are always present.

    The richer profile fields are populated from the ``/:screen_name`` endpoint;
    they stay optional so a lightweight author embedded in a tweet still maps.
    Protected accounts are out of MVP scope but the flag is modeled for clarity.
    """

    screen_name: str
    name: str
    id: str | None = None
    followers: int | None = None
    following: int | None = None
    tweets: int | None = None
    media_count: int | None = None
    description: str | None = None
    location: str | None = None
    joined: str | None = None
    protected: bool = False  # protected accounts are out of MVP scope
    verified: bool = False
    avatar_url: str | None = None
    banner_url: str | None = None


@dataclass
class UnavailableTweet:
    """A tweet the API could not show, recorded instead of archived.

    Comes from an FxEmbed tombstone (a placeholder with no text or author), for
    example a deleted reply inside a thread or a quoted tweet whose account is
    suspended. ``reason`` is the API's own word (``deleted``, ``suspended``,
    ``private``, ``unavailable``), or ``unknown`` when it gave none.
    """

    id: str | None
    url: str | None
    reason: str
    message: str = ""


@dataclass
class Article:
    """An X Article: long-form content attached to a tweet.

    The tweet's own ``text`` is empty for these; everything lives here. ``text`` is
    a readable approximation (the text of the text blocks, in order) and is NOT the
    full article: embedded media, tweets and dividers are ``atomic`` blocks with no
    text and exist only in ``content_raw``, which keeps the complete original
    ``{blocks, entityMap}`` so nothing is lost. Embedded media is not downloaded.
    """

    id: str | None = None
    title: str = ""
    preview_text: str = ""
    created_at: str | None = None
    modified_at: str | None = None
    text: str = ""
    cover_image: "Photo | None" = None
    content_raw: dict | None = None


@dataclass
class Tweet:
    """A single tweet modeled on the verified FxEmbed ``APITweet`` (R8.2).

    ``raw_text`` keeps the ``{ text, display_text_range, facets[] }`` structure
    whose media facets carry the photo-page URL (R8.2). ``quote_raw`` and
    ``poll_raw`` are retained as raw placeholders without full processing (R8.3).
    """

    id: str
    url: str
    text: str
    created_at: str
    created_timestamp: int
    author: User
    # { text, display_text_range, facets[] }; facets carry media -> photo-page URL (R8.2).
    raw_text: dict | None = None
    lang: str | None = None
    source: str | None = None
    replying_to: str | None = None
    replying_to_status: str | None = None
    is_note_tweet: bool = False  # observed in live responses
    community_note: dict | None = None
    # counts (R8.2)
    likes: int = 0
    retweets: int = 0
    replies: int = 0
    views: int | None = None
    bookmarks: int = 0
    quotes: int = 0
    possibly_sensitive: bool = False
    twitter_card: str | None = None
    media: Media | None = None
    # placeholders retained without full processing (R8.3)
    quote_raw: dict | None = None
    poll_raw: dict | None = None
    # Media shown on the page but not carried in ``media``: the photos/videos of
    # the quoted tweet, and the preview image of a link card (a scaled preview,
    # not an original). Mapped so they are downloaded and listed like any other.
    quote_media: Media | None = None
    card_image: Photo | None = None
    # Preview image of a link card shown inside the quoted tweet.
    quote_card_image: Photo | None = None
    # Set when the quoted tweet itself is unavailable (deleted, suspended, ...).
    quote_unavailable: UnavailableTweet | None = None
    article: Article | None = None
    # Service that produced this Tweet: "fxembed" | "syndication" | "twscrape" (R9).
    fetch_source: str = "fxembed"
    # Screen name of the reposting account on a timeline Repost (R4.1).
    reposted_by: str | None = None


@dataclass
class Thread:
    """The subject tweet plus the author self-thread (R3.2).

    ``root`` is always the subject tweet. ``tweets`` holds any additional
    self-thread tweets IF the ``/thread`` endpoint returns them (the multi-tweet
    container shape is UNVERIFIED per the design; see the thread-mapping task).
    """

    root: Tweet
    tweets: list[Tweet] = field(default_factory=list)
    # Tweets of the thread the API could not show; kept so the gap is visible.
    unavailable: list[UnavailableTweet] = field(default_factory=list)


def to_json_dict(model: Any) -> Any:
    """Convert any of the models above into a JSON-ready dict/list structure.

    Uses ``dataclasses.asdict`` so nested dataclasses (``author``, ``media``,
    ``photos``, ``videos``, ``root``) are recursively serialized. The result
    contains only plain ``dict`` / ``list`` / scalar values, ready for
    ``json.dump`` without a custom encoder. This lives with the models to keep
    the JSON contract DRY across every writer (single serialization point).
    """
    return asdict(model)

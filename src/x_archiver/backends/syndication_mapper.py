"""Map a ``cdn.syndication.twimg.com/tweet-result`` payload onto ``Tweet``.

Pure functions, no I/O. Field choices follow the live-verified fixtures
``test/spike-samples/syndication-photos.json`` and ``syndication-video.json``.

Known gaps of a syndication Tweet (visible through ``fetch_source``): no
``raw_text`` facets, no quote media, no card image, no view or repost counts.
"""

import logging
from datetime import UTC, datetime
from typing import Any

from x_archiver.models import Media, Photo, Tweet, User, Video

_LOGGER = logging.getLogger("x_archiver.syndication")

# FxEmbed's created_at format, so metadata.json holds one format only.
_FXEMBED_TIME_FORMAT = "%a %b %d %H:%M:%S +0000 %Y"


def to_fxembed_time(iso: str) -> tuple[str, int]:
    """Convert an ISO 8601 UTC time to FxEmbed's ``created_at`` and epoch seconds."""
    parsed = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    parsed = parsed.astimezone(UTC)
    # strftime's %a/%b follow the C locale unless setlocale is called; the app never does.
    return parsed.strftime(_FXEMBED_TIME_FORMAT), int(parsed.timestamp())


def _best_mp4(variants: list[dict[str, Any]]) -> str | None:
    """URL of the ``video/mp4`` variant with the highest bitrate, or ``None``."""
    mp4s = [v for v in variants if v.get("content_type") == "video/mp4" and v.get("url")]
    if not mp4s:
        return None
    return max(mp4s, key=lambda v: v.get("bitrate") or 0)["url"]


def _map_syndication_video(item: dict[str, Any]) -> Video | None:
    """Map one video or animated_gif entry; ``None`` (with a warning) if no mp4."""
    info = item.get("video_info") or {}
    url = _best_mp4(info.get("variants") or [])
    if url is None:
        _LOGGER.warning(
            "skipping %s without an mp4 variant: %s", item.get("type"), item.get("media_url_https")
        )
        return None
    size = item.get("original_info") or {}
    millis = info.get("duration_millis")
    return Video(
        type="gif" if item["type"] == "animated_gif" else "video",
        url=url,
        thumbnail_url=item["media_url_https"],
        width=size.get("width", 0),
        height=size.get("height", 0),
        format="video/mp4",
        duration=millis / 1000 if millis else None,
    )


def _map_syndication_media(details: list[dict[str, Any]]) -> Media:
    """Map ``mediaDetails`` onto ``Media``, keeping the original order (R8.5)."""
    photos: list[Photo] = []
    videos: list[Video] = []
    for item in details:
        kind = item.get("type")
        if kind == "photo":
            size = item.get("original_info") or {}
            photos.append(
                Photo(
                    type="photo",
                    url=item["media_url_https"] + "?name=orig",
                    width=size.get("width", 0),
                    height=size.get("height", 0),
                )
            )
        elif kind in ("video", "animated_gif"):
            video = _map_syndication_video(item)
            if video is not None:
                videos.append(video)
    return Media(photos=photos, videos=videos)


def _map_syndication_author(user: dict[str, Any]) -> User:
    return User(
        screen_name=user["screen_name"],
        name=user["name"],
        id=user.get("id_str"),
        verified=bool(user.get("verified") or user.get("is_blue_verified")),
        avatar_url=user.get("profile_image_url_https"),
    )


def map_syndication_tweet(raw: dict[str, Any]) -> Tweet:
    """Map a syndication ``Tweet`` payload onto ``Tweet`` with ``fetch_source="syndication"``."""
    author = _map_syndication_author(raw["user"])
    created_at, created_timestamp = to_fxembed_time(raw["created_at"])
    media = _map_syndication_media(raw.get("mediaDetails") or [])
    return Tweet(
        id=raw["id_str"],
        url=f"https://x.com/{author.screen_name}/status/{raw['id_str']}",
        text=raw.get("text", ""),
        created_at=created_at,
        created_timestamp=created_timestamp,
        author=author,
        lang=raw.get("lang"),
        likes=raw.get("favorite_count", 0),
        replies=raw.get("conversation_count", 0),
        possibly_sensitive=bool(raw.get("possibly_sensitive", False)),
        media=media if (media.photos or media.videos) else None,
        quote_raw=raw.get("quoted_tweet"),
        fetch_source="syndication",
    )

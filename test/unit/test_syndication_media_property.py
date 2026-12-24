"""Property test for the syndication mapper's media mapping."""

from hypothesis import given, settings
from hypothesis import strategies as st

from x_archiver.backends.syndication_mapper import map_syndication_tweet

_RAW_BASE = {
    "id_str": "1",
    "text": "t",
    "created_at": "2024-01-02T03:04:05.000Z",
    "user": {"screen_name": "u", "name": "U", "id_str": "2"},
}


@st.composite
def _media_entry(draw, index: int):
    kind = draw(st.sampled_from(["photo", "video", "animated_gif"]))
    item = {
        "type": kind,
        "media_url_https": f"https://pbs.twimg.com/media/m{index}.jpg",
        "original_info": {"width": 100, "height": 50},
    }
    if kind != "photo":
        # Unique bitrates keep "highest" unambiguous.
        bitrates = draw(st.lists(st.integers(0, 10**7), min_size=1, max_size=4, unique=True))
        item["video_info"] = {
            "variants": [
                {
                    "content_type": "video/mp4",
                    "bitrate": b,
                    "url": f"https://video.twimg.com/v{index}_{b}.mp4",
                }
                for b in bitrates
            ]
        }
    return item


@st.composite
def _media_details(draw):
    count = draw(st.integers(0, 20))
    return [draw(_media_entry(i)) for i in range(count)]


# Feature: login-free-timeline, Property 6: Syndication media mapping preserves every item
# Validates: Requirements 8.4, 8.5, 9.2
@settings(max_examples=100, deadline=None)
@given(details=_media_details())
def test_syndication_media_mapping_preserves_every_item(details):
    tweet = map_syndication_tweet({**_RAW_BASE, "mediaDetails": details})

    photos = [d for d in details if d["type"] == "photo"]
    videos = [d for d in details if d["type"] != "photo"]
    assert tweet.fetch_source == "syndication"

    if not details:
        assert tweet.media is None
        return

    assert [p.url for p in tweet.media.photos] == [
        d["media_url_https"] + "?name=orig" for d in photos
    ]
    expected = [
        max(d["video_info"]["variants"], key=lambda v: v["bitrate"])["url"] for d in videos
    ]
    assert [v.url for v in tweet.media.videos] == expected
    assert [v.type for v in tweet.media.videos] == [
        "gif" if d["type"] == "animated_gif" else "video" for d in videos
    ]

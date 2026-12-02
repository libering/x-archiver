"""X Articles: a tweet whose body lives in ``article``, not in ``text``.

Found with a real article tweet: ``text`` is empty and ``media`` is empty, so the
tool exited 0 and saved a tweet with no content at all (title and body lost).
Shapes mirror the live v2 response (45 blocks, 29 of them ``atomic`` embeds with
no text, plus an ``entityMap``).
"""

import json

from x_archiver.archiver import _collect_photos
from x_archiver.backends.fxembed_thread import map_v2_status
from x_archiver.models import to_json_dict

COVER = "https://pbs.twimg.com/media/G9rKDGFXUAAPHJZ.jpg"

ARTICLE = {
    "id": "2007138660165009408",
    "title": "this week on X",
    "preview_text": "january 2, 2026",
    "created_at": "2026-01-02T20:16:39.000Z",
    "modified_at": "2026-01-02T21:00:00.000Z",
    "cover_media": {
        "media_info": {
            "original_img_url": COVER,
            "original_img_width": 1600,
            "original_img_height": 640,
        }
    },
    "content": {
        "blocks": [
            {"type": "header-two", "text": "Headline", "key": "a"},
            {"type": "atomic", "text": " ", "key": "b"},
            {"type": "unstyled", "text": "Body paragraph.", "key": "c"},
        ],
        "entityMap": [{"key": "0", "value": {"type": "MEDIA"}}],
    },
}


def _status(**extra) -> dict:
    base = {
        "id": "100", "url": "https://x.com/x/status/100", "text": "", "created_at": "x",
        "created_timestamp": 1, "author": {"screen_name": "x", "name": "X"}, "media": {},
    }
    base.update(extra)
    return base


def test_article_title_and_dates_are_kept() -> None:
    article = map_v2_status(_status(article=ARTICLE)).article
    assert article is not None
    assert article.title == "this week on X"
    assert article.preview_text == "january 2, 2026"
    assert article.created_at == "2026-01-02T20:16:39.000Z"


def test_article_text_joins_text_blocks_and_skips_empty_embeds() -> None:
    article = map_v2_status(_status(article=ARTICLE)).article
    assert article.text == "Headline\n\nBody paragraph."


def test_raw_content_is_kept_whole_so_nothing_is_lost() -> None:
    article = map_v2_status(_status(article=ARTICLE)).article
    assert article.content_raw == ARTICLE["content"]  # includes blocks and entityMap


def test_cover_image_is_downloaded_like_any_photo() -> None:
    tweet = map_v2_status(_status(article=ARTICLE))
    assert tweet.article.cover_image.url == COVER
    assert (tweet.article.cover_image.width, tweet.article.cover_image.height) == (1600, 640)
    assert COVER in [p.url for p in _collect_photos([tweet])]


def test_tweet_without_article_is_unchanged() -> None:
    assert map_v2_status(_status()).article is None


def test_article_without_cover_or_content_still_maps() -> None:
    article = map_v2_status(_status(article={"id": "1", "title": "T"})).article
    assert article.title == "T" and article.cover_image is None and article.text == ""


def test_article_serializes_to_json() -> None:
    data = to_json_dict(map_v2_status(_status(article=ARTICLE)))
    assert json.loads(json.dumps(data))["article"]["title"] == "this week on X"

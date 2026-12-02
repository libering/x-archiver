"""Media that lives outside ``Tweet.media``: quoted-tweet media and link-card image.

Found by comparing archived output with the page: a tweet quoting another tweet
that carries 4 photos produced ``media: None`` (the photos sit under
``quote.media``), and a tweet showing a large link-preview image produced no
image (it sits under ``card.image``). Shapes below mirror live v2 responses.
"""

from x_archiver.archiver import _collect_photos, _collect_videos
from x_archiver.backends.fxembed_thread import map_v2_status

AUTHOR = {"screen_name": "u", "name": "U"}
PHOTO = {
    "type": "photo",
    "id": "1",
    "url": "https://pbs.twimg.com/media/QQQ.jpg?name=orig",
    "width": 10,
    "height": 20,
}


def _status(**extra) -> dict:
    base = {
        "id": "100",
        "url": "https://x.com/u/status/100",
        "text": "t",
        "created_at": "x",
        "created_timestamp": 1,
        "author": AUTHOR,
        "media": {},
    }
    base.update(extra)
    return base


def _quote(media: dict) -> dict:
    return {**_status(id="200", url="https://x.com/q/status/200"), "media": media}


def test_quote_photos_are_mapped_into_quote_media() -> None:
    tweet = map_v2_status(_status(quote=_quote({"photos": [PHOTO], "all": [PHOTO]})))
    assert tweet.quote_media is not None
    assert [p.url for p in tweet.quote_media.photos] == [PHOTO["url"]]
    assert tweet.media is None  # the tweet itself has none


def test_quote_without_media_leaves_quote_media_empty() -> None:
    assert map_v2_status(_status(quote=_quote({}))).quote_media is None
    assert map_v2_status(_status()).quote_media is None


def test_card_image_is_mapped_as_a_photo() -> None:
    card = {
        "url": "https://example.jp/page",
        "title": "T",
        "image": {"url": "https://pbs.twimg.com/card_img/1/abc?format=jpg&name=800x419",
                  "width": 800, "height": 419},
    }
    tweet = map_v2_status(_status(card=card))
    assert tweet.card_image is not None
    assert tweet.card_image.url == card["image"]["url"]
    assert (tweet.card_image.width, tweet.card_image.height) == (800, 419)


def test_card_without_image_is_ignored() -> None:
    assert map_v2_status(_status(card={"url": "https://e.jp", "title": "T"})).card_image is None


def test_collectors_include_quote_media_and_card_image() -> None:
    card_url = "https://pbs.twimg.com/card_img/1/abc?format=jpg"
    card = {"image": {"url": card_url, "width": 1, "height": 1}}
    tweet = map_v2_status(
        _status(media={"photos": [PHOTO]}, quote=_quote({"photos": [PHOTO]}), card=card)
    )
    urls = [p.url for p in _collect_photos([tweet])]
    assert urls.count(PHOTO["url"]) == 2  # own photo + quoted photo
    assert card_url in urls
    assert _collect_videos([tweet]) == []


def test_quoted_tweets_own_card_image_is_collected() -> None:
    """A quote whose quoted tweet carries a link card (found live: card_img missing)."""
    card_url = "https://pbs.twimg.com/card_img/2128111418981449728/rGh8iwFy?format=jpg&name=800x419"
    quote = {**_quote({}), "card": {"image": {"url": card_url, "width": 800, "height": 419}}}
    tweet = map_v2_status(_status(quote=quote))
    assert card_url in [p.url for p in _collect_photos([tweet])]


def test_outer_and_quoted_cards_are_both_collected() -> None:
    outer = "https://pbs.twimg.com/card_img/1/outer?format=jpg"
    inner = "https://pbs.twimg.com/card_img/2/inner?format=jpg"
    quote = {**_quote({}), "card": {"image": {"url": inner, "width": 1, "height": 1}}}
    tweet = map_v2_status(
        _status(quote=quote, card={"image": {"url": outer, "width": 1, "height": 1}})
    )
    urls = [p.url for p in _collect_photos([tweet])]
    assert outer in urls and inner in urls

"""Mapping from the FxEmbed **v2** thread envelope onto the ``Thread`` model.

This module isolates author self-thread parsing, which the design flagged as
UNVERIFIED. Task 8.1 probed a real 31-tweet self-thread and PROVED an endpoint
correction: the legacy ``/status/:id/thread`` route silently discards the
self-thread array (it returns only the focal tweet, identical to ``/status``).
The multi-tweet container is instead exposed by the MODERN v2 route
``GET https://api.fxtwitter.com/2/thread/:id``, whose envelope is::

    { status, thread, author, code }   # NOTE: no top-level `message`; code == 200

    - ``status``: the focal/root tweet object
    - ``author``: the author object
    - ``thread``: the ARRAY of self-thread tweets (root first, then chronological)

Confirmed against ``test/spike-samples/thread-multi.json``:
``thread[0].id == status.id`` (root duplicated as the first element), IDs are
strictly ascending (chronological), every element shares one author, and
``thread[1].replying_to`` points back to the root.

The v2 tweet ELEMENT schema differs from the legacy ``APITweet`` handled by
``map_api_tweet`` (see ``map_v2_status`` for the field-by-field differences),
so a dedicated v2 element mapper is used here rather than reusing the legacy
one. The generic ``map_author`` / ``map_media`` helpers from the shared leaf
module ``fxembed_mappers`` ARE reused (DRY), because the ``author`` and
``media`` sub-objects share their shape across both schema versions.
"""

from typing import Any

from x_archiver.backends.fxembed_mappers import (
    is_tombstone,
    map_article,
    map_author,
    map_card_image,
    map_media,
    map_quote_media,
    map_unavailable,
)
from x_archiver.models import Thread, Tweet


def map_thread(raw: dict[str, Any]) -> Thread:
    """Map a raw FxEmbed **v2** thread envelope onto a ``Thread`` (R3.1, R3.2).

    ``raw`` is the ``{ status, thread, author, code }`` v2 envelope; the caller
    handles response-code checking. Design choice, kept stable so downstream
    tests can rely on it: ``root`` is the subject tweet (mapped from ``status``)
    and ``tweets`` holds every OTHER tweet of the thread, oldest first. This yields a
    non-redundant model where ``root`` + ``tweets`` is the full self-thread in
    chronological order without repeating the subject tweet.

    When ``thread`` is absent or holds a single element (a lone tweet with no
    self-thread), ``tweets`` is empty and ``root`` is the subject tweet.
    """
    root = map_v2_status(raw["status"])
    # Do not assume where ``status`` sits in ``thread``: it is element 0 only when
    # the thread is entered at its first tweet. Entering mid-thread puts the
    # thread's opening tweet at index 0 and ``status`` further along. Select by
    # id instead, and order by id (X ids increase with time).
    elements = [e for e in (raw.get("thread") or []) if e.get("id") != root.id]
    # A tombstone (deleted, suspended, ...) has no text or author, so it is
    # recorded as unavailable instead of being mapped as a tweet.
    gone = [map_unavailable(e) for e in elements if is_tombstone(e)]
    others = sorted(
        (e for e in elements if not is_tombstone(e)),
        key=lambda element: int(element["id"]),
    )
    return Thread(
        root=root,
        tweets=[map_v2_status(element) for element in others],
        unavailable=gone,
    )


def map_v2_status(obj: dict[str, Any]) -> Tweet:
    """Map a single **v2** thread element onto a ``Tweet`` (R3.2).

    The v2 element schema diverges from the legacy ``APITweet``:

    - Renamed: legacy ``retweets`` -> v2 ``reposts``; legacy ``twitter_card``
      -> v2 ``embed_card``.
    - v2-only keys (``type``, ``media``, ``reposts``, ``embed_card``) and
      legacy-only keys (``color``, ``replying_to_status``, ``retweets``,
      ``source``, ``twitter_card``) are handled accordingly.
    - ``replying_to`` changed type: legacy is a string; v2 is an OBJECT
      ``{screen_name, status, url, profile_url}`` (or ``null`` for the root).
      We normalize it to the referenced status id string to keep the ``Tweet``
      model stable across both schema versions.

    Shared sub-objects (``author``, ``media``) reuse the generic mappers.
    """
    return Tweet(
        id=obj["id"],
        url=obj["url"],
        text=obj["text"],
        created_at=obj["created_at"],
        created_timestamp=obj["created_timestamp"],
        author=map_author(obj["author"]),
        raw_text=obj.get("raw_text"),
        lang=obj.get("lang"),
        # v2 has no `source`; leave it None rather than inventing a value.
        source=obj.get("source"),
        replying_to=_replying_to_status_id(obj.get("replying_to")),
        replying_to_status=obj.get("replying_to_status"),
        is_note_tweet=obj.get("is_note_tweet", False),
        community_note=obj.get("community_note"),
        likes=obj.get("likes", 0),
        # Renamed field: legacy `retweets` is `reposts` in v2.
        retweets=obj.get("reposts", 0),
        replies=obj.get("replies", 0),
        views=obj.get("views"),
        bookmarks=obj.get("bookmarks", 0),
        quotes=obj.get("quotes", 0),
        possibly_sensitive=obj.get("possibly_sensitive", False),
        # Renamed field: legacy `twitter_card` is `embed_card` in v2.
        twitter_card=obj.get("embed_card"),
        media=map_media(obj.get("media")),
        quote_raw=obj.get("quote"),
        poll_raw=obj.get("poll"),
        **_map_beyond_media(obj),
    )


def _map_beyond_media(obj: dict[str, Any]) -> dict[str, Any]:
    """Map what the page shows outside ``media``: the quoted tweet's media and
    card, the tweet's own link card, an X Article, and an unavailable quote."""
    quote = obj.get("quote")
    return {
        "quote_media": map_quote_media(quote),
        "card_image": map_card_image(obj.get("card")),
        "quote_card_image": map_card_image((quote or {}).get("card")),
        "quote_unavailable": map_unavailable(quote) if is_tombstone(quote) else None,
        "article": map_article(obj.get("article")),
    }


def _replying_to_status_id(replying_to: Any) -> str | None:
    """Normalize v2's object-form ``replying_to`` to a status id string.

    v2 exposes ``replying_to`` as ``{screen_name, status, url, profile_url}``
    (or ``null`` for the root tweet). We extract the ``status`` id so the
    ``Tweet.replying_to`` field carries the same string shape as the legacy
    schema. A defensive string fallback keeps a legacy-style string value
    working, and anything unexpected maps to ``None`` (fail soft on this
    optional field, not the whole thread).
    """
    if replying_to is None:
        return None
    if isinstance(replying_to, str):
        return replying_to
    if isinstance(replying_to, dict):
        return replying_to.get("status")
    return None

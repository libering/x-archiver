"""Links written in a tweet can be added to the ArchiveBot list (opt-in).

Decisions: off by default (the links are already in ``metadata.json``); only
``url`` facets count (not media pages, mentions or hashtags); the expanded URL is
used, never a ``t.co`` one; links inside a quoted tweet count; X's own links are
kept; shorteners are left as the API expanded them and nothing is ever fetched.
"""

import socket

import pytest

from x_archiver.archiver import Archiver, Writers
from x_archiver.cli import main
from x_archiver.models import Thread, Tweet, User
from x_archiver.target_resolver import TweetTarget

TWEET_URL = "https://x.com/u/status/1"
BLOG = "https://github.blog/news/post/"
SHORT = "https://bbc.in/abc123"
ARTICLE = "https://x.com/i/article/2115470892306464768"


def _facet(replacement, kind="url", original="https://t.co/AAAA") -> dict:
    return {"type": kind, "original": original, "replacement": replacement, "indices": [0, 1]}


def _tweet(facets=None, quote_facets=None) -> Tweet:
    quote = {"raw_text": {"text": "q", "facets": quote_facets}} if quote_facets else None
    return Tweet(
        id="1", url=TWEET_URL, text="t", created_at="x", created_timestamp=1,
        author=User(screen_name="u", name="U"),
        raw_text={"text": "t", "facets": facets} if facets is not None else None,
        quote_raw=quote,
    )


class _NoImages:
    def download(self, subdir, photos):
        return []


def _archive(tmp_path, tweet: Tweet, **kwargs) -> list[str]:
    class _Backend:
        def fetch_tweet(self, tweet_id):
            return Thread(root=tweet)

    writers = Writers.default()
    writers.image_downloader = _NoImages()
    Archiver(_Backend(), str(tmp_path), writers, **kwargs).archive_tweet(TweetTarget("1"))
    return (tmp_path / "1" / "archivebot-urls.txt").read_text(encoding="utf-8").splitlines()


def test_default_does_not_add_links(tmp_path) -> None:
    assert _archive(tmp_path, _tweet([_facet(BLOG)])) == [TWEET_URL]


def test_flag_adds_the_expanded_link_after_the_tweet_url(tmp_path) -> None:
    lines = _archive(tmp_path, _tweet([_facet(BLOG)]), include_links=True)
    assert lines == [TWEET_URL, BLOG]
    assert not any("t.co" in line for line in lines)


@pytest.mark.parametrize("kind", ["media", "mention", "hashtag"])
def test_only_url_facets_count(tmp_path, kind: str) -> None:
    lines = _archive(tmp_path, _tweet([_facet("https://x.com/u/status/1/photo/1", kind)]),
                     include_links=True)
    assert lines == [TWEET_URL]


def test_links_are_not_duplicated(tmp_path) -> None:
    facets = [_facet(BLOG), _facet(BLOG, original="https://t.co/BBBB"), _facet(TWEET_URL)]
    assert _archive(tmp_path, _tweet(facets), include_links=True) == [TWEET_URL, BLOG]


def test_links_in_the_quoted_tweet_are_included(tmp_path) -> None:
    lines = _archive(tmp_path, _tweet([], quote_facets=[_facet(BLOG)]), include_links=True)
    assert BLOG in lines


def test_x_own_links_are_kept(tmp_path) -> None:
    assert ARTICLE in _archive(tmp_path, _tweet([_facet(ARTICLE)]), include_links=True)


def test_shorteners_are_recorded_as_the_api_expanded_them(tmp_path) -> None:
    assert SHORT in _archive(tmp_path, _tweet([_facet(SHORT)]), include_links=True)


@pytest.mark.parametrize(
    "bad", ["javascript:alert(1)", "mailto:a@b.c", "ftp://x/y", "", None, "https://a b/c"]
)
def test_malformed_or_non_http_links_are_skipped(tmp_path, bad) -> None:
    assert _archive(tmp_path, _tweet([_facet(bad)]), include_links=True) == [TWEET_URL]


def test_tweets_without_raw_text_have_no_links(tmp_path) -> None:
    assert _archive(tmp_path, _tweet(None), include_links=True) == [TWEET_URL]


def test_links_are_never_fetched(tmp_path, monkeypatch) -> None:
    def _no_network(*args, **kwargs):
        raise AssertionError("a link must not be requested")

    monkeypatch.setattr(socket.socket, "connect", _no_network)
    _archive(tmp_path, _tweet([_facet(BLOG), _facet(SHORT)]), include_links=True)


def _spy_cli(monkeypatch, tmp_path, argv) -> dict:
    seen: dict = {}

    class _Spy(Archiver):
        def __init__(self, *args, **kwargs):
            seen.update(kwargs)
            super().__init__(*args, **kwargs)

    class _Backend:
        def fetch_tweet(self, tweet_id):
            return Thread(root=_tweet())

    writers = Writers.default()
    writers.image_downloader = _NoImages()
    monkeypatch.setattr("x_archiver.cli.Archiver", _Spy)
    monkeypatch.setattr(
        "x_archiver.cli.select_backend",
        lambda cookies_path=None, with_replies=False: _Backend(),
    )
    monkeypatch.setattr("x_archiver.archiver.Writers.default", classmethod(lambda cls: writers))
    main([*argv, "-o", str(tmp_path)])
    return seen


def test_cli_flag_enables_links(monkeypatch, tmp_path) -> None:
    assert _spy_cli(monkeypatch, tmp_path, ["20", "--include-links"]).get("include_links") is True


def test_cli_default_leaves_links_off(monkeypatch, tmp_path) -> None:
    assert _spy_cli(monkeypatch, tmp_path, ["20"]).get("include_links", False) is False

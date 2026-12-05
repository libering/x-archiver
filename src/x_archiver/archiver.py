"""Archiver orchestrator and backend selection (R10, R11).

This module is the coordination layer that ties a ``Backend`` (the fetch
source) to the four output writers (the artifact producers). It owns exactly
two cross-cutting policies and nothing else, keeping a single responsibility:

* **Failure strategy (R10).** A single-Target fetch fails fast: any exception
  from the backend or a writer propagates unchanged so the CLI can log a clear
  reason and exit non-zero (R10.1). A batch timeline fetch instead records each
  per-item failure into a ``FailureSummary`` and keeps going, so one bad tweet
  never aborts a whole timeline archive (R10.2), and the summary lists every
  failed item at the end (R10.3). No other error-masking fallback exists (R10.4).

* **Backend selection (R11.2).** ``select_backend`` returns the enhanced
  twscrape backend when a cookies file is supplied and the login-free FxEmbed
  backend otherwise. The twscrape import is deliberately *lazy* (inside the
  function) so this module — and the whole login-free MVP — imports and runs
  even before the enhanced backend module exists, and so a missing optional
  dependency only surfaces when a user actually opts into enhanced mode.

Artifact aggregation (which photos/videos/URLs each writer receives) is factored
into small module-level helpers so every public method stays well under the
50-line cap and the collection logic is DRY across the single-tweet and
timeline paths.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from x_archiver.backends.base import Backend
from x_archiver.models import Photo, Thread, Tweet, UnavailableTweet, User, Video
from x_archiver.output.archivebot_url_list_writer import ArchiveBotUrlListWriter
from x_archiver.output.image_downloader import ImageDownloader
from x_archiver.output.json_writer import JsonWriter
from x_archiver.output.pathing import target_subdir
from x_archiver.output.video_url_list_writer import VideoUrlListWriter
from x_archiver.target_resolver import TweetTarget, UserTarget


@dataclass
class Writers:
    """Bundle of the four artifact writers the Archiver depends on (R11.3).

    Grouping the writers into one value means the ``Archiver`` depends on a
    single collaborator bundle rather than four constructor parameters, so a
    new artifact type can be added by extending this container without changing
    the orchestrator's signature. ``default`` builds the production writers;
    tests inject fakes to assert the orchestrator invokes each one.
    """

    json_writer: JsonWriter
    image_downloader: ImageDownloader
    video_url_list_writer: VideoUrlListWriter
    archivebot_url_list_writer: ArchiveBotUrlListWriter

    @classmethod
    def default(cls) -> "Writers":
        """Build the standard set of production writers (sensible default)."""
        return cls(
            json_writer=JsonWriter(),
            image_downloader=ImageDownloader(),
            video_url_list_writer=VideoUrlListWriter(),
            archivebot_url_list_writer=ArchiveBotUrlListWriter(),
        )


@dataclass(frozen=True)
class FailedItem:
    """One recorded batch failure: the offending item id and a reason (R10.2)."""

    item_id: str
    reason: str


@dataclass
class FailureSummary:
    """Accumulates the per-item failures of a batch timeline fetch (R10.2, R10.3).

    A batch run never raises on a single bad item; it records the id and a
    human-readable reason here and continues. The CLI emits this summary at the
    end so the user sees exactly which items failed and why (R10.3).
    """

    failures: list[FailedItem] = field(default_factory=list)

    def record(self, item_id: str, reason: str) -> None:
        """Append one failed item and its reason to the summary (R10.2)."""
        self.failures.append(FailedItem(item_id=item_id, reason=reason))

    def has_failures(self) -> bool:
        """Return True when at least one item failed during the batch."""
        return bool(self.failures)

    def report(self) -> str:
        """Return a human-readable, newline-delimited list of failures (R10.3).

        Empty when nothing failed, so a caller can print it unconditionally and
        show a clean run as no failure lines.
        """
        return "\n".join(
            f"{item.item_id}: {item.reason}" for item in self.failures
        )


class Archiver:
    """Coordinate backend fetches and the four writers per the failure strategy.

    The Archiver holds no fetch or serialization logic of its own: it fetches
    through the injected ``Backend`` and produces artifacts through the injected
    ``Writers`` bundle, so both are replaceable without touching orchestration
    (R11.3). Its only responsibility is the R10 failure strategy — fail fast for
    a single Target, record-and-continue for a batch.
    """

    def __init__(
        self,
        backend: Backend,
        output_dir: str,
        writers: Writers,
        include_video_urls: bool = False,
        include_links: bool = False,
    ) -> None:
        """Store the fetch backend, base output directory, and writer bundle."""
        self._backend = backend
        self._output_dir = output_dir
        # Video files are large, so their direct URLs are added to the ArchiveBot
        # list only on request; they are always recorded in the video URL list.
        self._include_video_urls = include_video_urls
        # Links written in the tweets are already in metadata.json; adding them to
        # the ArchiveBot list is opt-in so the list does not grow unasked.
        self._include_links = include_links
        self._writers = writers

    def archive_tweet(self, target: TweetTarget) -> None:
        """Archive a single tweet + self-thread; fail fast on any error (R10.1).

        Fetches the ``Thread`` via the backend, then drives ALL FOUR writers
        into the per-target subdir. Any exception from the fetch or a writer
        propagates unchanged so the caller can log a clear reason and exit
        non-zero (R10.1); no error is masked (R10.4).
        """
        thread = self._backend.fetch_tweet(target.tweet_id)
        subdir = target_subdir(self._output_dir, target)
        tweets = _thread_tweets(thread)
        self._write_artifacts(subdir, tweets, user=None, unavailable=thread.unavailable)

    def archive_user_profile(self, target: UserTarget) -> None:
        """Archive a user profile only — no timeline (login-free path, R3.3).

        Fetches the ``User`` profile via the backend and writes a profile JSON
        artifact into the per-target subdir. This is the artifact the login-free
        backend *can* produce for a UserTarget; timeline fetching is a separate,
        enhanced-mode path. Fails fast on error like any single-Target op (R10.1).
        """
        user = self._backend.fetch_user_profile(target.screen_name)
        subdir = target_subdir(self._output_dir, target)
        self._writers.json_writer.write(subdir, [], user)

    def archive_user_timeline(
        self, target: UserTarget, limit: int | None
    ) -> FailureSummary:
        """Archive a user's timeline as one aggregated per-target subdir (R10.2).

        Iterates the backend timeline, collecting successfully fetched tweets
        while recording each per-item failure into the returned ``FailureSummary``
        and continuing (R10.2). All collected tweets are then written as a single
        aggregated artifact set (one JSON, an ``images/`` subfolder, one video
        list, one ArchiveBot list) into ``<out>/<screen_name>/``. The summary
        lists every failed item (R10.3).
        """
        summary = FailureSummary()
        tweets = self._collect_timeline(target, limit, summary)
        # Some backends map items while fetching and report the ones they had to
        # skip; fold those into the same summary (R10.2, R10.3).
        for item_id, reason in getattr(self._backend, "item_failures", []):
            summary.record(item_id, reason)
        subdir = target_subdir(self._output_dir, target)
        self._write_artifacts(subdir, tweets, user=None)
        return summary

    def _collect_timeline(
        self, target: UserTarget, limit: int | None, summary: FailureSummary
    ) -> list[Tweet]:
        """Drive the timeline iterator, recording failures and continuing (R10.2).

        The iterator itself is entered inside the try/except so a failure while
        producing the *next* item is recorded rather than aborting the batch.
        A per-item failure is keyed by the item's id when available, else by a
        positional marker, so the summary always names the offending item.
        """
        collected: list[Tweet] = []
        iterator = self._backend.fetch_user_timeline(target.screen_name, limit)
        index = 0
        while True:
            try:
                tweet = next(iterator)
            except StopIteration:
                break
            except Exception as error:  # noqa: BLE001 - record and continue (R10.2)
                summary.record(f"item[{index}]", str(error))
                index += 1
                continue
            collected.append(tweet)
            index += 1
        return collected

    def _write_artifacts(
        self,
        subdir: str,
        tweets: list[Tweet],
        user: User | None,
        unavailable: list[UnavailableTweet] | None = None,
    ) -> None:
        """Invoke all four writers for the given tweets (single vs batch shared).

        Centralizes the fan-out so both ``archive_tweet`` and
        ``archive_user_timeline`` produce the identical four-artifact set from a
        list of tweets, keeping the writer wiring DRY. Images go into an
        ``images/`` subfolder; the video and ArchiveBot lists aggregate all
        tweets in this Target.
        """
        photos = _collect_photos(tweets)
        videos = _collect_videos(tweets)
        tweet_urls = _collect_tweet_urls(tweets)
        # Video thumbnails are downloaded with the other images but are not
        # handed to ArchiveBot, so the two lists are kept apart.
        to_download = _unique_by_url(photos + _collect_thumbnails(tweets))

        self._writers.json_writer.write(subdir, tweets, user, unavailable=unavailable)
        self._writers.image_downloader.download(subdir, to_download)
        self._writers.video_url_list_writer.write(
            subdir, videos, tweet_urls, external_urls=_collect_external_urls(tweets)
        )
        archivebot_urls = tweet_urls + [photo.url for photo in photos]
        if self._include_video_urls:
            archivebot_urls += [video.url for video in videos]
        if self._include_links:
            archivebot_urls += _collect_links(tweets)
        self._writers.archivebot_url_list_writer.write(
            subdir, list(dict.fromkeys(archivebot_urls))
        )


def _thread_tweets(thread: Thread) -> list[Tweet]:
    """Flatten a ``Thread`` into one list, oldest tweet first (R3.2).

    The root subject tweet leads, followed by any additional self-thread tweets,
    matching the order the writers should serialize and archive.
    """
    # ``root`` is the tweet that was asked for, which is not necessarily the oldest
    # in the thread, so write the whole thread oldest first.
    return sorted([thread.root, *thread.tweets], key=lambda tweet: int(tweet.id))


def _collect_photos(tweets: Iterable[Tweet]) -> list[Photo]:
    """Collect every photo across the given tweets' media (R7.1)."""
    photos: list[Photo] = []
    for tweet in tweets:
        if tweet.media is not None:
            photos.extend(tweet.media.photos)
        # Also what the page shows beyond ``media``: the quoted tweet's
        # photos and the link card's preview image.
        if tweet.quote_media is not None:
            photos.extend(tweet.quote_media.photos)
        if tweet.card_image is not None:
            photos.append(tweet.card_image)
        if tweet.quote_card_image is not None:
            photos.append(tweet.quote_card_image)
        if tweet.article is not None and tweet.article.cover_image is not None:
            photos.append(tweet.article.cover_image)
    return photos


def _collect_videos(tweets: Iterable[Tweet]) -> list[Video]:
    """Collect every video across the given tweets' media (R7.2)."""
    videos: list[Video] = []
    for tweet in tweets:
        if tweet.media is not None:
            videos.extend(tweet.media.videos)
        if tweet.quote_media is not None:
            videos.extend(tweet.quote_media.videos)
    return videos


def _collect_thumbnails(tweets: Iterable[Tweet]) -> list[Photo]:
    """Collect the thumbnail of every video/GIF, including quoted tweets' videos.

    The thumbnail is a scaled still frame, so its size is unknown (0) and it is
    mapped to a ``Photo`` only so the normal image download can fetch it.
    """
    return [
        Photo(type="photo", url=video.thumbnail_url, width=0, height=0)
        for video in _collect_videos(tweets)
        if video.thumbnail_url
    ]


def _collect_external_urls(tweets: Iterable[Tweet]) -> list[str]:
    """Collect URLs of media hosted off X (e.g. a YouTube embed), as given.

    Any site is accepted, but only ``http(s)`` URLs; these are recorded in the
    video URL list and never fetched, so the download allow-list is unaffected.
    """
    urls: list[str] = []
    for tweet in tweets:
        for media in (tweet.media, tweet.quote_media):
            external = media.external_raw if media is not None else None
            url = external.get("url") if isinstance(external, dict) else None
            if isinstance(url, str) and url.startswith(("http://", "https://")):
                urls.append(url)
    return list(dict.fromkeys(urls))


def _unique_by_url(photos: list[Photo]) -> list[Photo]:
    """Drop repeated URLs (first wins) so one image is not downloaded twice."""
    seen: set[str] = set()
    unique: list[Photo] = []
    for photo in photos:
        if photo.url not in seen:
            seen.add(photo.url)
            unique.append(photo)
    return unique


def _collect_links(tweets: Iterable[Tweet]) -> list[str]:
    """Collect the links written in the tweets' text, expanded and de-duplicated.

    Reads the ``url`` entries of ``raw_text.facets`` (not media pages, mentions or
    hashtags) of each tweet and of the tweet it quotes, and takes ``replacement``,
    the expanded URL, so no ``t.co`` address is returned. Shorteners such as
    ``bbc.in`` stay as expanded: following them is URLTeam's job, and doing it here
    would mean requesting arbitrary third-party hosts. Only ``http(s)`` URLs without
    whitespace are kept; the rest are skipped. Nothing here makes a request.
    """
    links: list[str] = []
    for tweet in tweets:
        sources = (tweet.raw_text, (tweet.quote_raw or {}).get("raw_text"))
        for raw_text in sources:
            for facet in (raw_text or {}).get("facets") or []:
                url = facet.get("replacement") if facet.get("type") == "url" else None
                if _is_listable_link(url):
                    links.append(url)
    return list(dict.fromkeys(links))


def _is_listable_link(url: object) -> bool:
    """True for an ``http(s)`` URL that fits on one list line."""
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return False
    return not any(ch.isspace() or ord(ch) < 0x20 for ch in url)


def _collect_tweet_urls(tweets: Iterable[Tweet]) -> list[str]:
    """Collect the permalink URL of each tweet, preserving order."""
    return [tweet.url for tweet in tweets]


def select_backend(cookies_path: str | None, backoff: Any = None) -> Backend:
    """Return the enhanced backend when cookies are given, else login-free (R11.2).

    With no ``cookies_path`` the default login-free ``FxEmbedBackend`` is used —
    the fully working, tested MVP path. When a ``cookies_path`` is supplied the
    enhanced ``TwscrapeBackend`` is selected; it is imported LAZILY here so this
    module stays importable before the enhanced backend (and its ``twscrape``
    dependency) exist, and so an unavailable enhanced path only fails when a
    user actually opts into it. ``backoff`` is typed loosely to avoid a hard
    import of ``BackoffPolicy`` (also enhanced-mode only).
    """
    if not cookies_path:
        # Import here to keep the login-free path free of any enhanced-mode
        # module coupling; FxEmbed is always available.
        from x_archiver.backends.fxembed_backend import FxEmbedBackend

        return FxEmbedBackend()

    # Lazy import: the enhanced backend and its twscrape dependency are only
    # required when the user opts into cookie-based enhanced mode (R11.2).
    from x_archiver.backends.twscrape_backend import TwscrapeBackend

    return TwscrapeBackend(cookies_path=cookies_path, backoff=backoff)

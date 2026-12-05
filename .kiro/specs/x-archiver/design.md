# Design Document

## Overview

X-Archiver is an MVP command-line tool that verifies whether public X (formerly Twitter) content can still be archived in 2026. It fetches a Tweet and its author self-Thread (and a User profile) through a default login-free Backend built on the FxEmbed API, and optionally fetches a User's timeline through an enhanced, cookie-based Backend built on twscrape. For each Target it emits four artifacts into a per-Target subdirectory: structured JSON metadata, original-resolution images, a video URL list, and an ArchiveBot-feedable URL list.

This document defines both the high-level architecture and the low-level interfaces. Per project rules, the design is **interface-first**: data models and the Backend abstract interface are fully specified here, before any concrete implementation. All deliverables (code, comments, README, docs) are written in **English**.

Design principles enforced throughout:
- Single responsibility per module; single file <= 500 lines; single function <= 50 lines.
- Fail-fast, no error-masking fallback (except the documented batch-continue behavior).
- Pluggable Backends behind one abstract interface (future: Seesaw / WARC / video download).
- SOLID / DRY; shared helpers for cross-cutting concerns (path naming, HTTP).

## Architecture

### System diagram

```mermaid
flowchart TD
    CLI[cli.py] --> Resolver[TargetResolver]
    Resolver --> Target{Target type}
    CLI --> Archiver[Archiver orchestrator]
    Archiver --> Select{cookies.json provided?}
    Select -->|no| Fx[FxEmbedBackend default]
    Select -->|yes| Tw[TwscrapeBackend enhanced]
    Fx --> FxClient[FxEmbedClient httpx]
    FxClient --> API[api.fxtwitter.com]
    Fx --> Models[Data models: Tweet/User/Thread/Media]
    Tw --> Models
    Models --> Writers[Output writers]
    Writers --> JSON[JsonWriter]
    Writers --> IMG[ImageDownloader]
    Writers --> VID[VideoUrlListWriter]
    Writers --> AB[ArchiveBotUrlListWriter]
    JSON --> OutDir[(per-target subdir)]
    IMG --> OutDir
    VID --> OutDir
    AB --> OutDir
```

### Component responsibilities

| Component | Responsibility | Requirements |
|---|---|---|
| `cli` | Parse arguments (target, `-o` output dir, `--cookies`, `--limit`); invoke Archiver. | R2, R5, R12 |
| `TargetResolver` | Normalize varied input into a structured `Target` (`TweetTarget` / `UserTarget`); fail fast on unsupported input. | R2 |
| `Archiver` | Orchestrate: select Backend by cookies presence, resolve target, fetch, invoke all writers; enforce failure strategy. | R10, R11 |
| `Backend` (ABC) | Abstract fetch interface implemented by both backends; declares capabilities. | R11 |
| `FxEmbedBackend` | Login-free fetch of Tweet + self-Thread + User profile via `FxEmbedClient`; maps responses to data models. | R3, R8, R9 |
| `FxEmbedClient` | Thin httpx wrapper for `api.fxtwitter.com`; mandatory identifying User-Agent; response-code handling. | R3, R9 |
| `TwscrapeBackend` | Enhanced timeline fetch via twscrape with Backoff_Protection; read-only cookies. | R5, R6 |
| `models` | Dataclasses modeling the verified FxEmbed schema (Tweet/User/Thread/Media/Photo/Video). | R7, R8 |
| `JsonWriter` | Serialize models to structured JSON metadata. | R1 |
| `ImageDownloader` | Download images using the returned `url` as-is (already `?name=orig`). | R1, R7 |
| `VideoUrlListWriter` | Write `Video.url` links to a plain-text list (no download). | R1, R7 |
| `ArchiveBotUrlListWriter` | Write a plain-text URL list feedable to `!ao < file`. | R1 |
| `pathing` (helper) | Build per-Target output subdirectory paths (DRY). | R1 |
| `errors` | Exception hierarchy for fail-fast handling. | R9, R10 |

### Module / directory layout

```
x-archiver/
├── pyproject.toml
├── README.md                     # English
├── src/x_archiver/
│   ├── __init__.py
│   ├── cli.py                    # entry point / arg parsing
│   ├── archiver.py               # Archiver orchestrator
│   ├── target_resolver.py        # TargetResolver + Target types
│   ├── errors.py                 # exception hierarchy
│   ├── models.py                 # dataclasses (split if > 500 lines)
│   ├── backends/
│   │   ├── __init__.py
│   │   ├── base.py               # Backend ABC + Capability enum
│   │   ├── fxembed_client.py     # httpx wrapper (get_status / get_thread_v2 / get_user)
│   │   ├── fxembed_mappers.py    # shared author/media -> model mappers (DRY leaf; avoids import cycle)
│   │   ├── fxembed_backend.py    # login-free backend + map_api_tweet + map_api_user
│   │   ├── fxembed_thread.py     # v2 /2/thread envelope -> Thread (map_thread / map_v2_status)
│   │   ├── backoff.py            # BackoffPolicy (enhanced-mode safeguards, pure policy)
│   │   ├── twscrape_mapper.py    # map_twscrape_tweet(obj) -> Tweet (HIGH RISK isolation)
│   │   └── twscrape_backend.py   # enhanced backend (cookie-only) + backoff wiring
│   └── output/
│       ├── __init__.py
│       ├── pathing.py            # per-target subdir helper
│       ├── json_writer.py
│       ├── image_downloader.py
│       ├── video_url_list_writer.py
│       └── archivebot_url_list_writer.py
├── test/
│   ├── spike-samples/            # saved real JSON fixtures
│   └── unit/ , integration/
```

**Naming convention (PEP 8 for a Python open-source deliverable).** Top-level project directories are kebab-case (e.g. `spike-samples/`). Inside the Python package, modules use snake_case filenames, classes use PascalCase, and functions/helpers use snake_case (e.g. `target_subdir`, `select_backend`). This intentionally follows PEP 8 rather than the generic camelCase-helper steering rule, because the artifact is an English-language Python project handed to the Archive Team and must pass standard Python linters (ruff / flake8) without custom naming exceptions.

## Components and Interfaces

### Data models (`models.py`) — interface-first

Modeled precisely on the live-verified FxEmbed schema (`test/spike-samples/fxembed-schema.md`). MVP fully models photos and videos; `quote`, `poll`, `external`, `mosaic` are retained as optional placeholder fields without full processing (R8.3).

```python
from dataclasses import dataclass, field
from typing import Optional

@dataclass
class Photo:
    # url already carries ?name=orig — download as-is, never re-append (R7.1)
    type: str            # 'photo'
    url: str
    width: int
    height: int

@dataclass
class Video:
    # url is the SINGLE direct mp4 link this MVP records (R7.2, R7.3).
    # IMPLEMENTATION CORRECTION (Task 13.1 live probe): the real FxEmbed video object
    # DOES carry multi-bitrate `formats` / `variants` arrays plus a `publisher` key —
    # contrary to the earlier "no formats array" assumption. The MVP intentionally
    # models only the single top-level `url` (url-only, no download per R7.2) and the
    # mapper tolerates/ignores the extra keys. A future video-download phase must model them.
    type: str            # 'video' | 'gif'
    url: str
    thumbnail_url: str
    width: int
    height: int
    format: str          # usually 'video/mp4'
    duration: Optional[float] = None

@dataclass
class Media:
    photos: list[Photo] = field(default_factory=list)
    videos: list[Video] = field(default_factory=list)
    # MVP placeholders retained without full processing (R8.3)
    all_raw: Optional[list] = None
    external_raw: Optional[dict] = None
    mosaic_raw: Optional[dict] = None

@dataclass
class User:
    screen_name: str
    name: str
    id: Optional[str] = None
    followers: Optional[int] = None
    following: Optional[int] = None
    tweets: Optional[int] = None
    media_count: Optional[int] = None
    description: Optional[str] = None
    location: Optional[str] = None
    joined: Optional[str] = None
    protected: bool = False          # protected accounts are out of MVP scope
    verified: bool = False
    avatar_url: Optional[str] = None
    banner_url: Optional[str] = None

@dataclass
class Tweet:
    id: str
    url: str
    text: str
    created_at: str
    created_timestamp: int
    author: User
    raw_text: Optional[dict] = None   # { text, display_text_range, facets[] }; facets carry media -> photo-page URL (R8.2)
    lang: Optional[str] = None
    source: Optional[str] = None
    replying_to: Optional[str] = None
    replying_to_status: Optional[str] = None
    is_note_tweet: bool = False       # observed in live responses
    community_note: Optional[dict] = None
    # counts (R8.2)
    likes: int = 0
    retweets: int = 0
    replies: int = 0
    views: Optional[int] = None
    bookmarks: int = 0
    quotes: int = 0
    possibly_sensitive: bool = False
    twitter_card: Optional[str] = None
    media: Optional[Media] = None
    # placeholders retained without full processing (R8.3)
    quote_raw: Optional[dict] = None
    poll_raw: Optional[dict] = None

@dataclass
class Thread:
    # The subject tweet plus the author self-thread (R3.2).
    # `root` is always the subject tweet. `tweets` holds the ADDITIONAL self-thread
    # tweets (the confirmed v2 `thread[]` array minus its first element, which
    # duplicates `root`). See the CONFIRMED note below for the endpoint/shape.
    root: Tweet
    tweets: list[Tweet] = field(default_factory=list)
```

> ✅ **CONFIRMED (Task 8.1 probe) — self-thread lives on the v2 `/2/thread/:id` route, NOT `/status/:id/thread`.**
> The earlier spike was right that the LEGACY `/status/:id/thread` route returns the same
> `{ code, message, tweet }` envelope as `/status/:id` — because it DISCARDS the self-thread
> array entirely (it returns only the focal tweet). The 2026 probe against a real 31-tweet
> self-thread confirmed the multi-tweet container is exposed by the MODERN v2 route
> `GET https://api.fxtwitter.com/2/thread/:id`, whose envelope is `{ status, thread, author, code }`
> (note: no top-level `message`). `thread` is the array of self-thread tweets; `thread[0]`
> duplicates `status` (the root), ids are strictly ascending (chronological), and `thread[1]`
> `replying_to` points back to the root. The v2 tweet ELEMENT schema differs from the legacy
> `APITweet` (renames: `retweets`→`reposts`, `twitter_card`→`embed_card`; `replying_to` is an
> OBJECT `{screen_name, status, url}` not a string), so a dedicated `map_v2_status` maps v2
> elements while `map_thread(raw) -> Thread` (in `fxembed_thread.py`) isolates the whole
> thread parse. Fixture: `test/spike-samples/thread-multi.json`.

### FxEmbed response envelope

```python
@dataclass
class FxEmbedResponse:
    code: int                    # 200 / 401 / 404 / 500
    message: str                 # OK / PRIVATE_TWEET / NOT_FOUND / API_FAIL
    tweet: Optional[dict]        # raw APITweet dict, or None / tombstone (R9.5)
```

`FxEmbedBackend` maps the raw `tweet` dict into the `Tweet` dataclass; a dedicated `map_api_tweet(raw: dict) -> Tweet` function keeps parsing isolated and unit-testable against the saved spike fixtures.

### Target types & resolver (`target_resolver.py`)

```python
from dataclasses import dataclass

@dataclass(frozen=True)
class TweetTarget:
    tweet_id: str

@dataclass(frozen=True)
class UserTarget:
    screen_name: str

Target = TweetTarget | UserTarget

class TargetResolver:
    def resolve(self, raw_input: str) -> Target:
        """Normalize x.com/twitter.com URL, raw tweet id, or @username/username
        into a Target. Raise UnsupportedInputError on no match (R2.3)."""
```

Resolution rules (R2): a URL or path containing `/status/<digits>` -> `TweetTarget`; a bare all-digit string -> `TweetTarget`; `@name` or a bare handle matching `[A-Za-z0-9_]{1,15}` -> `UserTarget`; otherwise `UnsupportedInputError`.

### Backend abstract interface (`backends/base.py`)

```python
from abc import ABC, abstractmethod
from enum import Enum, auto
from collections.abc import Iterator

class Capability(Enum):
    TWEET = auto()          # fetch single tweet + self-thread
    USER_PROFILE = auto()
    USER_TIMELINE = auto()

class Backend(ABC):
    @abstractmethod
    def capabilities(self) -> set[Capability]: ...

    @abstractmethod
    def fetch_tweet(self, tweet_id: str) -> Thread:
        """Fetch a tweet and its author self-thread (R3.1, R3.2)."""

    @abstractmethod
    def fetch_user_profile(self, screen_name: str) -> User:
        """Fetch a user profile (R3.3)."""

    @abstractmethod
    def fetch_user_timeline(self, screen_name: str, limit: int | None) -> Iterator[Tweet]:
        """Yield timeline tweets. FxEmbedBackend raises CapabilityError (R4.1)."""
```

- `FxEmbedBackend.capabilities()` -> `{TWEET, USER_PROFILE}` (no `USER_TIMELINE`); its `fetch_user_timeline` raises `CapabilityError` (R4.1).
- `TwscrapeBackend.capabilities()` -> `{USER_TIMELINE}` (timeline is exclusively the enhanced path).

### FxEmbed HTTP client (`backends/fxembed_client.py`)

```python
import httpx

USER_AGENT = "x-archiver/0.1 (+https://wiki.archiveteam.org)"  # identifying UA is MANDATORY (R3.4)

class FxEmbedClient:
    BASE = "https://api.fxtwitter.com"

    def __init__(self, client: httpx.Client | None = None): ...

    def get_status(self, tweet_id: str) -> FxEmbedResponse:      # /status/:id  (R3.1)
    def get_thread(self, tweet_id: str) -> FxEmbedResponse:      # /status/:id/thread (legacy; DISCARDS self-thread array — kept only for the FxEmbedResponse contract)
    def get_thread_v2(self, tweet_id: str) -> dict:             # /2/thread/:id (R3.2) — the CONFIRMED self-thread route; raw {status, thread, author, code}
    def get_user(self, screen_name: str) -> dict:                # /:screen_name (R3.3)
```

Response-code handling (R9) is centralized in a `_raise_for_code(resp: FxEmbedResponse)` helper:

| code / message | Action |
|---|---|
| 200 OK | return parsed response (R9.1) |
| 401 PRIVATE_TWEET | raise `PrivateTweetError` (R9.2) |
| 404 NOT_FOUND | raise `TweetNotFoundError` (R9.3) |
| 500 API_FAIL | raise `ApiFailureError` (R9.4) |
| 404 with `tweet=None` or `type=="tombstone"` | raise `DeletedTweetError` (R9.5) |

### Twscrape enhanced backend (`backends/twscrape_backend.py`)

```python
class TwscrapeBackend(Backend):
    def __init__(self, cookies_path: str, backoff: "BackoffPolicy"): ...
    # loads read-only cookies (auth_token + ct0); no password login (R5.4)
```

`BackoffPolicy` encapsulates all Backoff_Protection (R6), keeping timeline logic clean:

```python
@dataclass
class BackoffPolicy:
    min_delay_s: float = 1.0        # randomized 1-3s inter-request delay (R6.1)
    max_delay_s: float = 3.0
    soft_cap_per_window: int = ...  # per-account cap in a 15-min window (R6.2)
    window_seconds: int = 900
    max_empty_pages: int = 3        # early stop (R6.5)
    error_rate_threshold: float = ...

    def sleep_before_request(self) -> None: ...        # random delay
    def on_response(self, status_code: int) -> None:   # 429 -> exponential backoff + cooldown (R6.3)
    def should_stop(self, empty_pages: int, error_rate: float) -> bool: ...
```

Concurrency is fixed at 1 (R6.4). Cookies are used read-only; no like/follow/post calls exist anywhere in the module (R6.6).

> ⚠️ **STILL UNVERIFIED against the live network — HIGH RISK — twscrape object → `Tweet` mapping.**
> twscrape returns its own tweet objects (attribute access), whose shape differs entirely
> from the FxEmbed `APITweet`. The mapping is isolated in `map_twscrape_tweet(obj) -> Tweet`
> (in `twscrape_mapper.py`).
>
> **No disposable-account cookie was available (Task 15.1 contingency).** Rather than a live
> capture, the object shape was derived from the INSTALLED twscrape package's own model
> fields and saved as an explicitly-marked SCHEMA REFERENCE at
> `test/spike-samples/twscrape-tweet.json` (NOT a live capture). The mapper + backend are
> fully unit-tested against fakes, but the real twscrape wiring has NOT been run against the
> network. Its integration test is **skipped by default** (opt in via `RUN_TWSCRAPE_IT=1` +
> `X_ARCHIVER_TWSCRAPE_COOKIE`).
>
> **Confirmed field deltas the mapper handles** (twscrape vs FxEmbed): `id_str`→id,
> `rawContent`→text, `likeCount`/`retweetCount`/`replyCount`/`quoteCount`/`bookmarkedCount`→counts,
> `friendsCount`→following, `blue`/`verified`→verified; photos have NO `?name=orig` (we append it)
> and NO width/height (sentinel 0); videos expose a multi-bitrate `variants[]` (we pick the
> highest-bitrate `video/mp4`) with `duration` in MILLISECONDS (÷1000); `animated[]`→`type='gif'`.
> Until run against a disposable account, treat enhanced mode as experimental; the login-free
> FxEmbed path is the demonstrable, network-verified core of the MVP.

### Output writers (`output/`)

```python
# pathing.py — DRY per-target subdir naming (R1.2)
def target_subdir(base_dir: str, target: Target) -> str:
    """<base>/<tweet_id> for TweetTarget, <base>/<screen_name> for UserTarget."""

class JsonWriter:
    def write(self, subdir: str, tweets: list[Tweet], user: User | None) -> str: ...

class ImageDownloader:
    def download(self, subdir: str, photos: list[Photo]) -> list[str]:
        """Download each photo.url as-is (already ?name=orig); never re-append (R7.1).
        Filename: derived from the media basename in the URL path
        (e.g. .../media/DHEXH7RV0AAUwKj.jpg?name=orig -> DHEXH7RV0AAUwKj.jpg).
        The pbs.twimg.com media basename is globally unique, preventing collisions
        across multiple photos in one tweet. A numeric index prefix is added only
        if two basenames ever collide."""

class VideoUrlListWriter:
    def write(self, subdir: str, videos: list[Video], tweet_urls: list[str]) -> str:
        """Write video.url direct links + tweet URLs; no download (R7.2)."""

class ArchiveBotUrlListWriter:
    def write(self, subdir: str, urls: list[str]) -> str:
        """Plain-text URL list feedable to `!ao < file` (R1.1)."""
```

### Orchestrator (`archiver.py`)

```python
class Archiver:
    def __init__(self, backend: Backend, output_dir: str, writers: "Writers"): ...

    def archive_tweet(self, target: TweetTarget) -> None:
        """Single-target: fail fast on error (R10.1)."""

    def archive_user_profile(self, target: UserTarget) -> None:
        """Login-free path: fetch the User profile only (no timeline) and write a
        profile JSON artifact. Used when a UserTarget is given without cookies (R3.3)."""

    def archive_user_timeline(self, target: UserTarget, limit: int | None) -> "FailureSummary":
        """Enhanced batch: record failed items, continue, return failure summary (R10.2, R10.3)."""

def select_backend(cookies_path: str | None, backoff: BackoffPolicy) -> Backend:
    """TwscrapeBackend if cookies provided, else FxEmbedBackend (R11.2)."""
```

**UserTarget dispatch (resolves the R3.3 / R4.2 / US-5 interaction):**
- `UserTarget` + cookies present → `archive_user_timeline` (enhanced, R5/R6).
- `UserTarget` + no cookies → `archive_user_profile` runs (login-free profile, R3.3) AND the CLI prints a clear notice that *timeline* fetching requires enhanced mode ("provide --cookies cookies.json"), then exits non-zero. This satisfies R4.2/US-5 (no crash, no silent failure) while still delivering the profile artifact the login-free backend *can* produce. The profile fetch itself is not treated as the failed timeline request.

**Output layout & artifact aggregation (R1.2):**
- A `TweetTarget` produces one subdir `<out>/<tweet_id>/` containing the four artifacts (JSON of the tweet + self-thread, images, video URL list, ArchiveBot URL list).
- A `UserTarget` timeline produces one subdir `<out>/<screen_name>/`. Within it, the JSON metadata is a single file covering all fetched tweets; images go into an `images/` subfolder; the video URL list and ArchiveBot URL list are each a single aggregated file for the whole timeline. This keeps one subdir per Target (R1.2) rather than one per tweet, which would fragment a timeline archive.

**`--limit` semantics:** `--limit` applies only to `archive_user_timeline`. For a `TweetTarget` or a login-free `UserTarget` profile it is ignored with a one-line info log (not an error), since those paths fetch a bounded, single object.

## Data Models

See the `models.py` block above. Key schema-driven decisions (from the verified spike):
1. Top-level envelope is `{ code, message, tweet }`; container type is `APITweet` (not `APITwitterStatus`).
2. `Photo.url` already carries `?name=orig` -> `ImageDownloader` uses it verbatim (R7.1).
3. `Video.url` is a single direct mp4; `type` is `'video' | 'gif'`. CORRECTION (Task 13.1 live probe): the API DOES return multi-bitrate `formats`/`variants` arrays; the MVP records only the single top-level `url` (R7.2, R7.3) and ignores the extra arrays.
4. `quote` / `poll` / `external` / `mosaic` are retained as raw placeholders for a future phase (R8.3).

## Error Handling

Exception hierarchy (`errors.py`), all fail-fast, no error-masking fallback (R10.4):

```python
class ArchiverError(Exception): ...
class UnsupportedInputError(ArchiverError): ...     # R2.3
class PrivateTweetError(ArchiverError): ...         # R9.2
class TweetNotFoundError(ArchiverError): ...        # R9.3
class DeletedTweetError(ArchiverError): ...         # R9.5
class ApiFailureError(ArchiverError): ...           # R9.4
class MissingCookieError(ArchiverError): ...        # R5.3
class CapabilityError(ArchiverError): ...           # R4.1
class UnsafeContentError(ArchiverError): ...        # security guard (path traversal / SSRF)
```

- **Single-target** (`archive_tweet`): any exception propagates and is logged with a clear reason, then the process exits non-zero (R10.1).
- **Batch timeline** (`archive_user_timeline`): a per-item failure is caught, recorded into a `FailureSummary`, and iteration continues; the summary is emitted at the end (R10.2, R10.3).
- `MissingCookieError` is raised when a provided `cookies.json` lacks `auth_token` or `ct0` (R5.3).
- **FxEmbed transport failures.** All three client calls (`get_status`, `get_thread_v2`, `get_user`) go through one `_request` method. A connection error, timeout, non-JSON body or non-object body raises `ApiFailureError("FxEmbed unavailable; login-free path cannot proceed (...)")` with the cause chained, so the CLI exits non-zero with one clear line instead of a raw httpx/JSON traceback.
- **v2 thread route code mapping.** `get_thread_v2` maps the body's `code` through the same `_raise_for_code` as the legacy route (the v2 envelope's `status` plays the role of `tweet`): 401 -> `PrivateTweetError`, 404 -> `TweetNotFoundError`, a 404 with null `status` -> `DeletedTweetError`, 500 and other codes -> `ApiFailureError`. The v2 route returns the same null `status` for a deleted and a never-existing id, so that message says "deleted or does not exist". An earlier version used `raise_for_status()` here, which leaked `httpx.HTTPStatusError` on the main `fetch_tweet` path; it was found and fixed during hardening.

### Security hardening (defense-in-depth on untrusted content)

Everything the archiver writes to disk or downloads is ultimately derived from an EXTERNAL API response (FxEmbed / twscrape), which is **untrusted input**. A dedicated leaf module `output/safety.py` centralizes two guards, both failing fast with `UnsafeContentError`:

- **Path-traversal guard — `safe_path_component(component)`.** Re-validates each Target id / screen name / media filename at the filesystem sink (not trusting that `TargetResolver` already sanitized it). Rejects empty values, path separators, parent references (`..`), absolute/drive-qualified paths, and null bytes, so a crafted value cannot escape the per-Target output directory. Wired into `pathing.target_subdir` and `ImageDownloader`.
- **SSRF / download guard — `ensure_allowed_media_url(url)`.** `ImageDownloader` fetches media URLs taken verbatim from the API response; this guard restricts fetches to `https` on an exact host allow-list (`pbs.twimg.com`, `video.twimg.com`), blocking `file://`, internal/metadata addresses (e.g. `169.254.169.254`), and suffix/userinfo host spoofing (`pbs.twimg.com.evil.com`, `pbs.twimg.com@evil.com`).

A second hardening pass probed the real error paths and closed four more gaps:

- **Download failures are archiver errors.** `ImageDownloader` wraps transport errors and non-2xx statuses in `ApiFailureError` naming the file, rejects any body over `MAX_IMAGE_BYTES` (100 MB) with `UnsafeContentError`, and never follows redirects, so an allow-listed host cannot bounce a download to an internal address.
- **ASCII-only ids.** `TargetResolver` matches `[0-9]` instead of `\d`, which in Python also accepts other Unicode digits that must not become a tweet id or directory name.
- **One URL, one line.** `ensure_single_line_url` refuses any URL containing whitespace or control characters before the ArchiveBot and video lists are written. The lists are consumed line by line (`!ao < file`) and their entries come from an untrusted API response, so a line break would otherwise inject extra crawl targets.
- **Batch continue on the real enhanced backend.** `TwscrapeBackend` used to collect the whole timeline before yielding, so one bad item produced zero tweets and a failure mislabelled `item[0]`. It now maps each item on its own, records skipped items in `item_failures`, and `Archiver.archive_user_timeline` folds them into the `FailureSummary` (R10.2, R10.3). The earlier unit test used a hand-written generator backend and so never exercised this structure.

- **Intermittent profile 404.** Live probing found `GET /:screen_name` alternating between 200 and 404 for the same existing account (4 of 6 requests for one account, and once for NASA), while `/2/thread/:id` stayed stable over 16 requests. `get_user` therefore retries a 404 up to `PROFILE_404_RETRIES` (3) times with a growing delay and only then reports it, with a message that does not claim the account is gone (it may not exist, may be suspended, or FxEmbed may be unstable). Other codes are not retried. Cause unknown; the observation is what the retry is based on. After the change, 8 consecutive CLI runs against the previously failing account all succeeded.

- **Media outside `Tweet.media`.** Comparing output with the page showed two kinds of image the tool missed: the photos of a *quoted* tweet (they sit under `quote.media`, same shape as `media`, e.g. 4 photos on one live example) and the preview image of a *link card* (`card.image`, an 800x419 scaled preview, not an original). `Tweet` gains `quote_media: Media | None` and `card_image: Photo | None`, mapped by `map_quote_media` / `map_card_image` and included by the archiver's photo/video collectors, so they are downloaded and listed for ArchiveBot like any other media. Card image URLs carry their type in `?format=jpg` rather than the path, so a missing extension is recovered from a whitelist of image formats only. Still not handled: polls, and the card's destination link itself.

- **Video URLs in the ArchiveBot list are opt-in.** Live runs showed the ArchiveBot list carried tweet permalinks and images but never the video, the one item most worth fetching. Because video files are large, `Archiver(include_video_urls=...)` / `--include-video` adds every video, GIF and quoted-tweet video direct URL to that list; the default is off and the video URL list is unchanged either way. The tool still never downloads a video. Verified live on a 78-second tweet: default list = 1 line, with the flag = 2 lines, 0 mp4 files on disk.
- **Verified on real tweets of each kind** (not only fixtures): a 31-tweet self-thread (31 unique permalinks in order), a poll (full results kept in `poll_raw`), a GIF (`type: gif`, `tweet_video/*.mp4`), a video that quotes another tweet, and a long-form note tweet (249 characters, identical to the live text).

- **Entering a thread mid-way.** The earlier mapper assumed `thread[0]` is the requested tweet. Live, entering at the 5th tweet returned the thread starting at its FIRST tweet, so the requested tweet was duplicated and the opening tweet dropped (the 31-tweet tests only ever entered at the first tweet). `map_thread` now selects by id: `root` stays the requested tweet and `tweets` is every other tweet of the thread, oldest first; the archiver writes the whole thread in id (time) order. Tested against the real capture entered at five different positions.
- **The API does not return the same thread from every entry point.** Entering Naval's thread at its first tweet returned 31 tweets; entering at the middle or the end returned 41, the extra 10 being his own later replies. FxEmbed seems to expand around the requested tweet rather than return the whole thread; its rule is not known. To capture a long thread completely, request its LAST tweet (or one near the end), and compare against the page.

- **X Articles were silently lost.** A real article tweet has an empty `text` and empty `media`; the whole article sits in `article` (title, a Draft.js-style `content` with `blocks` and `entityMap`, cover image). The tool exited 0 and saved a 1.5 KB file with none of it. `Tweet.article: Article | None` now keeps the title, preview, dates, a readable `text` (the text blocks joined) and the cover image (downloaded), plus the complete original `content` in `content_raw`. In the live example 29 of 45 blocks are textless `atomic` embeds, so `text` is only an approximation (390 characters) and embedded media and tweets are NOT downloaded; they exist only in `content_raw`. Metadata went from 1.5 KB to 28 KB.
- **Replying to someone else archives the parent too.** Entering at a reply (e.g. a reply to tweet 20) returns the parent as well, so the archive holds the reply and what it replies to, by two different authors. This is kept on purpose: a reply saved without its parent loses its meaning. It means the output is the conversation chain, not strictly the author's own self-thread.

- **A quoted tweet's own link card.** A tweet quoting a tweet that carries a link card put the card image under `quote.card`, which was not read (the earlier fix covered only the outer `card` and `quote.media`). `Tweet.quote_card_image` now maps it and the collector includes it.
- **Broad real-data check.** 60 real tweets sampled from 7 accounts (plus one sample per feature: 17/6/4-photo tweets, community note, card, repost, reply, mosaic, quote+card) were archived with the live CLI and compared to the media URLs in the API response: 0 failures, 0 tracebacks, and the one genuine omission was the quoted card above. The remaining 'missing' URLs were `.m3u8` playlists and video thumbnails, which are deliberately not collected (a video is recorded as one mp4; each flagged tweet was confirmed to have its mp4). Video thumbnails (`Video.thumbnail_url`) are read but not downloaded. Not covered by any sample: sensitive-content media and a quote of an unavailable tweet. Embedded external media (e.g. a YouTube embed) is kept only as `external_raw` and not listed, because it is not on an allow-listed host.

- **Video thumbnails are downloaded; they are not listed for ArchiveBot.** Each video, GIF and quoted-tweet video has a still-frame `thumbnail_url` on `pbs.twimg.com` (8 KB to 118 KB in live samples; inside the download allow-list). It is downloaded with the other images, but kept out of the ArchiveBot list, so the archiver now holds two separate lists: what to download, and what to hand to ArchiveBot. The download list drops repeated URLs so one image is fetched once. Live check on a video, a quoted video and a GIF: each saved file's size equals the API's.
- **External media URLs are recorded, never fetched.** A tweet can embed media from another site (a live example: a YouTube player) that exists only in `media.external`; the tweet text did not contain it. Its URL is written as given (`.../embed/ID`, not rewritten to `watch?v=`) to `video-urls.txt`, between the video and tweet URLs, for any site as long as it is `http(s)`. It is never added to the ArchiveBot list, not even with `--include-video`, and listing it does not touch the download allow-list because nothing is downloaded. Only one external-media kind (a YouTube embed, 2 samples) was observed, so other sites' shapes are unverified.

- **Links in the tweet text are opt-in for the ArchiveBot list.** A sample of 135 real tweets: 58 had `url` entries in `raw_text.facets`, `text` already held the expanded URLs (no `t.co` in any), and about 7 in 10 of those links equalled the link card's URL. Nothing was lost from the JSON; the links were just in no list. `--include-links` (`Archiver(include_links=True)`, default off) adds the `replacement` (expanded) URL of every `url` facet of each tweet and of its quoted tweet, de-duplicated, after the tweet and image URLs. Media-page, mention and hashtag facets are excluded; links to x.com (for example an article) are kept; only `http(s)` URLs without whitespace are kept and the rest are skipped. Shorteners (`bbc.in`, `nyti.ms` and `gh.io` were the most common hosts) are deliberately left as expanded: resolving them would mean requesting arbitrary third-party hosts, which needs its own safety design and is URLTeam's job. A test asserts no network connection is made. Enhanced-mode (twscrape) tweets carry no `raw_text`, so they yield no links. Live check: the specified tweet gains its link only with the flag, and 24 real linked tweets showed 0 problems.

- **Tombstones are reported by their reason.** A live tweet from a protected account came back as HTTP 404 with `status: {type: tombstone, reason: private, message: ...}` and the tool called it deleted, because any tombstone was treated as a deletion. The client now checks a tombstone before the HTTP code and maps its `reason`: `private` -> `PrivateTweetError`, `deleted` -> `DeletedTweetError`, anything else (`suspended`, `unavailable`, or none) -> `UnavailableTweetError`, keeping the API's message. A null `status` is still reported as "deleted or does not exist".
- **Tombstones inside a thread or as a quote are recorded.** A tombstone has an id, url, reason and message but no text or author, so mapping one as a tweet raised `KeyError('text')` and the whole archive failed with a traceback. `map_thread` now records each one as an `UnavailableTweet` in `Thread.unavailable`, and `metadata.json` always carries an `unavailable` list (empty when there is none); a quoted tombstone goes to `Tweet.quote_unavailable`. Verified on synthetic data in the live tombstone shape only: no real thread containing a tombstone was found to test against. Live regression: a 35-tweet thread still archives with `unavailable: []`, and the private tweet still fails with the private-account message and writes no files.

Additionally, `MissingCookieError` from a cookies.json parse failure **does not interpolate the underlying error** into its message, so a decode error cannot echo cookie values into logs (the original cause is still chained via `from error`). Secrets stay out of source and VCS: `cookies.json` and friends are git-ignored.

## Testing Strategy

Framework: `pytest`; final gate runs the full suite plus lint (R12.6).

- **Unit — models / mapping**: `map_api_tweet` parsed against saved fixtures in `test/spike-samples/` (`text-tweet.json`, `photo-tweet.json`, `thread.json`, `user-profile.json`). Assert photo `url` retains `?name=orig`, counts, author, self-thread assembly.
- **Unit — TargetResolver**: URL forms, raw id, `@handle`, bare handle, and unsupported input (-> `UnsupportedInputError`).
- **Unit — FxEmbedClient response codes**: mock httpx responses for 200 / 401 / 404 / 500 and the deleted (null / tombstone) case -> correct exceptions (R9).
- **Unit — writers**: JSON structure, image download path logic (mock HTTP), video URL list format, ArchiveBot list format; per-target subdir naming.
- **Unit — BackoffPolicy**: delay bounds, 429 -> exponential backoff + cooldown, early-stop conditions (R6).
- **Unit — security guards** (`test/unit/test_safety.py`): `safe_path_component` rejects traversal/absolute/drive/null inputs; `ensure_allowed_media_url` rejects non-https, `file://`, metadata, off-allow-list, and spoofed-host URLs (SSRF).
- **Unit — capability gating**: `FxEmbedBackend.fetch_user_timeline` raises `CapabilityError`; no-cookie timeline request produces the R4.2 message and non-zero exit.
- **Integration — login-free chain**: `TweetTarget` -> four artifacts, using a mocked `FxEmbedClient` seeded from fixtures (US-1).
- **Integration — enhanced mode**: `TwscrapeBackend` with a mocked twscrape client -> timeline tweets + backoff invoked; default-skipped when no credentials.

**Verification gaps (probe-before-code) — resolved during implementation:**
- **Video sample — CLOSED.** A real video tweet was captured to `test/spike-samples/video-tweet.json` (Task 13.1). It revealed the live object also carries multi-bitrate `formats`/`variants` arrays; the MVP records the single mp4 `url` only and the mapper ignores the extra keys. Verified by `test/unit/test_video_mapping.py`.
- **Thread container — CLOSED.** A real 31-tweet self-thread was captured to `test/spike-samples/thread-multi.json` (Task 8.1). It confirmed the container is the v2 `/2/thread/:id` route (`{status, thread, author, code}`), NOT the legacy `/status/:id/thread` route (which discards the array). `map_thread`/`map_v2_status` were written against the confirmed shape and tested in `test/unit/test_fxembed_thread.py`.
- **twscrape object — PARTIALLY CLOSED (no live cookie).** No disposable-account cookie was available, so the object shape was derived from the installed twscrape package and saved as a marked SCHEMA REFERENCE (`test/spike-samples/twscrape-tweet.json`, Task 15.1). `map_twscrape_tweet` is unit-tested against it with fakes; the enhanced integration test stays skipped-by-default until a disposable cookie exists.
- **Login-free chain — network-verified.** Beyond the mocked tests, the login-free path was run against the LIVE `api.fxtwitter.com` for a text tweet, an image tweet (real `?name=orig` original downloaded), and a no-cookie user profile (correct enhanced-mode notice + non-zero exit).

## Design-to-Requirements Traceability

| Requirement | Covered by |
|---|---|
| R1 Four artifacts / per-target subdir / English | writers, `pathing.target_subdir`, English deliverables rule |
| R2 Input normalization | `TargetResolver` |
| R3 Login-free tweet + thread + profile + UA | `FxEmbedBackend`, `FxEmbedClient` (`USER_AGENT`) |
| R4 Login-free timeline restriction | `Capability`, `CapabilityError`, CLI R4.2 message |
| R5 Enhanced activation / cookies / no password | `selectBackend`, `TwscrapeBackend`, `MissingCookieError` |
| R6 Backoff protection | `BackoffPolicy`, single concurrency, read-only cookies |
| R7 Media handling | `Photo`/`Video` models, `ImageDownloader`, `VideoUrlListWriter` |
| R8 FxEmbed data model / interface-first | `models.py`, `map_api_tweet`, this design |
| R9 Response codes | `FxEmbedClient._raise_for_code`, exceptions |
| R10 Failure strategy | `Archiver` single vs batch, `FailureSummary` |
| R11 Pluggable backends | `Backend` ABC, `selectBackend` |
| R12 Runtime / deps / quality | Python 3.13 venv, httpx/twscrape/pytest, size caps, naming, test+lint gate |
| Security (untrusted content) | `output/safety.py` guards, `UnsafeContentError`, cookie-redacted errors, git-ignored secrets |

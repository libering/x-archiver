# Requirements Document

## Introduction

X-Archiver is an MVP / prototype command-line tool for the Archive Team to verify whether public content on X (formerly Twitter) can still be scraped in 2026, despite X's aggressive anti-scraping measures. The tool fetches public Tweets, author self-Threads, and User profiles through a default login-free Backend (the FxEmbed / fxtwitter API), and optionally fetches a User's timeline through an enhanced cookie-based Backend (twscrape). For each Target it produces four archival artifacts: structured JSON metadata, downloaded original-resolution images, a video URL list, and an ArchiveBot-feedable URL list.

This document defines the functional and non-functional requirements. All deliverables produced by this project — source code, code comments, the README, and any Archive-Team-facing documentation — SHALL be written in English, because the Archive Team community communicates primarily in English. This requirements document is written in English to stay consistent with those deliverables.

The scope is strictly MVP. Out of scope: scaling / distribution / deduplication / incremental crawling, Seesaw grab script / Warrior / tracker integration, WARC packaging, the official paid API, search / hashtag scraping, any write operation (posting / liking / following), video file downloading, and password login.

## Glossary

- **X_Archiver**: The overall command-line tool defined by this specification.
- **Tweet**: A single post on X, identified by a numeric id and containing text, timestamp, author, counts, and optional Media.
- **User**: An X account, identified by a screen name (username).
- **Thread**: The original author's continuous self-reply chain, expanded from a single Tweet.
- **Conversation**: The limited reply context around a Tweet that FxEmbed can provide (scope is limited).
- **Media**: Media attached to a Tweet — images or videos. Images are archived at original resolution; videos are recorded as URLs only.
- **Backend**: A switchable fetching implementation behind an abstract interface. Two Backends exist: the FxEmbed_Backend and the Twscrape_Backend.
- **FxEmbed_Backend**: The default login-free Backend, using the FxEmbed / fxtwitter public API (api.fxtwitter.com, no API key). Capabilities: single Tweet, author self-Thread, and User profile. It cannot fetch a paginated User timeline.
- **Twscrape_Backend**: The optional enhanced Backend, using twscrape with read-only cookies. Enabled only when a cookies.json file (containing auth_token and ct0) is provided. Used to fetch a User's timeline.
- **Login_Free_Mode**: The default operating mode, which uses only the FxEmbed_Backend and never attempts User-timeline fetching.
- **Enhanced_Mode**: The operating mode activated when a cookies.json file is provided, which uses the Twscrape_Backend with Backoff_Protection.
- **Target**: A normalized fetch objective — either a Tweet Target (a tweet id) or a User Target (a screen name).
- **Target_Resolver**: The component that normalizes varied inputs into a structured Target.
- **Backoff_Protection**: The set of rate-limiting safeguards applied in Enhanced_Mode (randomized delay, per-account soft cap, HTTP 429 exponential backoff with account cooldown, single concurrency, and early stop).
- **APITweet**: The top-level tweet object returned by FxEmbed inside the response envelope `{ code, message, tweet }`.
- **APIPhoto**: A photo Media object `{ type, url, width, height }`, whose `url` already carries `?name=orig`.
- **APIVideo**: A video Media object `{ type, url, thumbnail_url, width, height, format, duration }`, whose `url` is a single direct mp4 link (no multi-bitrate formats array).
- **ArchiveBot_URL_List**: A plain-text file of URLs suitable for feeding to ArchiveBot via `!ao < file`.

## Requirements

### Requirement 1: Four Archival Artifacts Per Target

**User Story:** As an Archive Team contributor, I want each Target to produce a consistent set of archival artifacts, so that I can rescue X content in a reusable, ArchiveBot-compatible form.

#### Acceptance Criteria

1. THE X_Archiver SHALL produce, for each Target, four artifacts: structured JSON metadata, downloaded image files at original resolution, a video URL list as plain text, and an ArchiveBot_URL_List as plain text.
2. THE X_Archiver SHALL write all four artifacts into a per-Target subdirectory named after the tweet id (for a Tweet Target) or the screen name (for a User Target).
3. THE X_Archiver SHALL write all source code, code comments, the README, and Archive-Team-facing documentation in English.

### Requirement 2: Input Normalization

**User Story:** As a User of the tool, I want to pass a URL, a raw id, or a username in any common form, so that I do not have to pre-format my input.

#### Acceptance Criteria

1. WHEN a Target input is provided, THE Target_Resolver SHALL normalize an x.com URL, a twitter.com URL, or a raw numeric tweet id into a Tweet Target before fetching.
2. WHEN a Target input is provided, THE Target_Resolver SHALL normalize an `@username` or a bare `username` into a User Target before fetching.
3. IF a Target input matches no supported form, THEN THE Target_Resolver SHALL fail fast with a logged reason that identifies the unsupported input.

### Requirement 3: Login-Free Tweet And Thread Fetching

**User Story:** As an Archive Team contributor, I want to fetch a single Tweet and its author self-Thread without any credentials, so that I can archive public content at low risk.

#### Acceptance Criteria

1. WHEN a Tweet Target is provided in Login_Free_Mode, THE FxEmbed_Backend SHALL fetch the single Tweet via the `/status/:id` endpoint.
2. WHEN a Tweet Target is provided in Login_Free_Mode, THE FxEmbed_Backend SHALL fetch the author self-Thread via the `/status/:id/thread` endpoint, which includes upstream Tweets.
3. WHEN a User Target is provided in Login_Free_Mode, THE FxEmbed_Backend SHALL fetch the User profile via the `/:screen_name` endpoint.
4. THE FxEmbed_Backend SHALL set an HTTP User-Agent header that identifies the X_Archiver application on every request to api.fxtwitter.com.

### Requirement 4: Login-Free Mode Timeline Restriction

**User Story:** As a User running without credentials, I want the tool to clearly tell me when timeline fetching is unavailable, so that I understand why and how to enable it, without a crash or silent failure.

#### Acceptance Criteria

1. WHILE operating in Login_Free_Mode, THE X_Archiver SHALL NOT attempt User-timeline fetching.
2. IF a User Target requests a timeline while no cookies.json file is provided, THEN THE X_Archiver SHALL inform the User that timeline fetching requires Enhanced_Mode and SHALL exit without a crash or a silent failure.

### Requirement 5: Enhanced Mode Activation

**User Story:** As an Archive Team contributor with a disposable account, I want the tool to activate the enhanced Backend when I supply cookies, so that I can fetch a User's timeline.

#### Acceptance Criteria

1. WHERE a cookies.json file containing auth_token and ct0 is provided, THE X_Archiver SHALL activate Enhanced_Mode using the Twscrape_Backend.
2. WHEN Enhanced_Mode is active and a User Target is provided, THE Twscrape_Backend SHALL fetch the User's timeline.
3. IF a provided cookies.json file is missing auth_token or ct0, THEN THE X_Archiver SHALL fail fast with a logged reason that identifies the missing cookie field.
4. THE X_Archiver SHALL NOT support password login and SHALL accept credentials only by importing an existing cookies.json file.

### Requirement 6: Enhanced Mode Backoff Protection

**User Story:** As an Archive Team contributor, I want enhanced fetching to be conservative and read-only, so that I minimize the risk of account limiting or banning.

#### Acceptance Criteria

1. WHILE fetching a timeline in Enhanced_Mode, THE Twscrape_Backend SHALL apply a randomized inter-request delay between 1 and 3 seconds.
2. WHILE fetching a timeline in Enhanced_Mode, THE Twscrape_Backend SHALL enforce a per-account soft request cap within a 15-minute window.
3. IF an HTTP 429 response is received in Enhanced_Mode, THEN THE Twscrape_Backend SHALL apply exponential backoff and place the affected account into a cooldown state.
4. WHILE fetching a timeline in Enhanced_Mode, THE Twscrape_Backend SHALL use a single concurrent request.
5. WHEN consecutive empty pages are encountered or the error rate exceeds its threshold, THE Twscrape_Backend SHALL stop early rather than looping indefinitely.
6. THE Twscrape_Backend SHALL use cookies as read-only and SHALL NOT perform like, follow, or post operations.

### Requirement 7: Media Handling

**User Story:** As an Archive Team contributor, I want original-resolution images saved and video links recorded, so that I preserve image fidelity while deferring video downloading to a later phase.

#### Acceptance Criteria

1. WHEN a Tweet contains an APIPhoto, THE X_Archiver SHALL download the image using the returned `url` as-is, which already carries `?name=orig`, and SHALL NOT re-append `:orig` or `?name=orig`.
2. WHEN a Tweet contains an APIVideo, THE X_Archiver SHALL record the `APIVideo.url` single direct mp4 link in the video URL list and SHALL NOT download the video.
3. THE X_Archiver SHALL treat `APIVideo.url` as a single direct link and SHALL NOT expect a multi-bitrate formats array.

### Requirement 8: FxEmbed Response Data Model

**User Story:** As a developer, I want the tool to model the live-verified FxEmbed schema precisely, so that metadata extraction is accurate and testable against the tested response structure.

#### Acceptance Criteria

1. WHEN parsing an FxEmbed response, THE FxEmbed_Backend SHALL read the top-level envelope `{ code, message, tweet }` where `tweet` is an APITweet.
2. THE FxEmbed_Backend SHALL extract from an APITweet the fields id, url, text, raw_text, created_at, created_timestamp, lang, source, author, the counts (likes, retweets, replies, views, bookmarks, quotes), possibly_sensitive, and twitter_card.
3. WHERE an APITweet contains a `media` object, THE FxEmbed_Backend SHALL read its `photos` and `videos` collections for the MVP and SHALL retain `all`, `external`, `mosaic`, `quote`, and `poll` as placeholder fields without full processing.
4. THE X_Archiver SHALL define its data models and the Backend abstract interface before any concrete Backend implementation.

### Requirement 9: FxEmbed Response Code Handling

**User Story:** As a User, I want clear, distinct handling of FxEmbed error responses, so that I understand whether a Tweet is private, missing, deleted, or the API failed.

#### Acceptance Criteria

1. WHEN FxEmbed returns code 200, THE FxEmbed_Backend SHALL treat the response as a successful fetch.
2. IF FxEmbed returns code 401 PRIVATE_TWEET, THEN THE FxEmbed_Backend SHALL fail fast with a logged reason indicating the Tweet is private.
3. IF FxEmbed returns code 404 NOT_FOUND, THEN THE FxEmbed_Backend SHALL fail fast with a logged reason indicating the Tweet was not found.
4. IF FxEmbed returns code 500 API_FAIL, THEN THE FxEmbed_Backend SHALL fail fast with a logged reason indicating an upstream API failure.
5. IF FxEmbed returns code 404 with `tweet` equal to null or a tombstone object, THEN THE FxEmbed_Backend SHALL treat the Tweet as deleted and SHALL log a reason indicating deletion.

### Requirement 10: Failure Strategy

**User Story:** As a User, I want single fetches to fail loudly but batch runs to survive individual failures, so that one bad item does not abort a whole timeline archive.

#### Acceptance Criteria

1. IF a single-Target fetch fails, THEN THE X_Archiver SHALL fail fast and log a clear reason for the failure.
2. IF a single item within a batch timeline fetch fails, THEN THE X_Archiver SHALL record the failed item and continue processing the remaining items.
3. WHEN a batch timeline fetch completes, THE X_Archiver SHALL emit a failure summary listing every recorded failed item.
4. THE X_Archiver SHALL NOT add error-masking fallback behavior other than the documented batch-continue behavior defined in this requirement.

### Requirement 11: Pluggable Backend Architecture

**User Story:** As an Archive Team product owner, I want Backends to be pluggable behind an abstract interface, so that future paths (Seesaw / WARC / video download) can be added without rewriting the core.

#### Acceptance Criteria

1. THE X_Archiver SHALL expose fetching through a single Backend abstract interface implemented by both the FxEmbed_Backend and the Twscrape_Backend.
2. WHEN selecting a Backend, THE X_Archiver SHALL choose the Twscrape_Backend if a cookies.json file is provided and SHALL otherwise choose the FxEmbed_Backend.
3. THE X_Archiver SHALL keep each Backend implementation replaceable without modifying the orchestration or the output artifact writers.

### Requirement 12: Runtime, Dependencies, And Code Quality Constraints

**User Story:** As a developer, I want the project to follow the agreed runtime, dependency, and structural constraints, so that the code stays maintainable and verifiable.

#### Acceptance Criteria

1. THE X_Archiver SHALL run on Python 3.13 within a project-local virtual environment.
2. THE X_Archiver SHALL use httpx for HTTP requests, twscrape for the Enhanced_Mode Backend, and pytest for tests.
3. THE X_Archiver SHALL keep every single source file at or below 500 lines and every single function at or below 50 lines.
4. THE X_Archiver SHALL place test files under a tests (or test) directory and documentation under a docs directory.
5. THE X_Archiver SHALL name directories in kebab-case, components in PascalCase, and helper functions in camelCase.
6. WHEN the implementation is finalized, THE X_Archiver SHALL pass its automated pytest suite and its lint checks.

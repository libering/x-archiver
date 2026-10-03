# Implementation Plan

Each task is test-driven and produces a runnable increment. Tasks are ordered so the
login-free core (the demonstrable MVP) is complete and verifiable before the high-risk,
unverified enhanced (twscrape) path. Probe-before-code steps are embedded where the design
flagged unverified assumptions (thread container, video sample, twscrape object). All code,
comments, and docs are written in English.

- [x] 1. Project scaffolding and tooling
  - Create the package layout under `src/x_archiver/` and `test/` (kebab-case dirs) per the design.
  - Add `pyproject.toml` targeting Python 3.11+ (dev on 3.13), with dependencies: httpx, twscrape, pytest; configure ruff/flake8 lint (PEP 8 snake_case; no custom naming exceptions).
  - Add a project-local venv setup note and a minimal English README stub.
  - _Requirements: R12.1, R12.2, R12.4, R12.5_

- [x] 2. Data models (interface-first)
  - Implement `models.py` dataclasses exactly as designed: `Photo`, `Video`, `Media`, `User`, `Tweet` (including `raw_text`, counts, `is_note_tweet`, `community_note`), and `Thread`.
  - Retain `quote_raw` / `poll_raw` / `all_raw` / `external_raw` / `mosaic_raw` as placeholders.
  - Write unit tests: construct each model, assert serialization to a JSON-ready dict; assert `Photo.url` is stored verbatim (no `:orig` re-append).
  - _Requirements: R7.1, R7.3, R8.2, R8.3, NFR interface-first_

- [x] 3. Exception hierarchy
  - Implement `errors.py` with `ArchiverError` base and `UnsupportedInputError`, `PrivateTweetError`, `TweetNotFoundError`, `DeletedTweetError`, `ApiFailureError`, `MissingCookieError`, `CapabilityError`.
  - Write unit tests asserting the hierarchy (all subclass `ArchiverError`).
  - _Requirements: R2.3, R4.1, R5.3, R9.2, R9.3, R9.4, R9.5, R10.4_

- [x] 4. Backend abstract interface
  - Implement `backends/base.py`: `Capability` enum and `Backend` ABC with `capabilities`, `fetch_tweet`, `fetch_user_profile`, `fetch_user_timeline`.
  - Write unit tests: the ABC cannot be instantiated; a minimal fake subclass satisfies the interface.
  - _Requirements: R11.1_

- [x] 5. Target resolver
  - Implement `target_resolver.py`: `TweetTarget`, `UserTarget`, and `TargetResolver.resolve` normalizing x.com/twitter.com URLs, raw tweet id, `@handle`, and bare handle.
  - Write unit tests covering every input form plus unsupported input raising `UnsupportedInputError`.
  - _Requirements: R2.1, R2.2, R2.3_

- [x] 6. FxEmbed HTTP client with response-code handling
  - Implement `backends/fxembed_client.py`: `FxEmbedClient` over httpx with the mandatory identifying `USER_AGENT`; methods `get_status`, `get_thread`, `get_user`; centralized `_raise_for_code`.
  - Write unit tests mocking httpx for 200 / 401 / 404 / 500 and the deleted (tweet=null / tombstone) case, asserting the correct exception per code.
  - _Requirements: R3.4, R9.1, R9.2, R9.3, R9.4, R9.5_

- [x] 7. FxEmbed tweet mapping (fixtures)
  - Implement `map_api_tweet(raw) -> Tweet` in `fxembed_backend.py`, parsing the envelope `{ code, message, tweet }`.
  - Write unit tests against saved fixtures `test/spike-samples/text-tweet.json` and `photo-tweet.json`: assert counts, author, `raw_text`, and that `Photo.url` retains `?name=orig`.
  - _Requirements: R8.1, R8.2, R7.1_

- [x] 8. Probe + implement thread mapping
  - [x] 8.1 Probe: fetch a real author self-thread tweet, save the response to `test/spike-samples/thread-multi.json`, and confirm the multi-tweet container shape (the design flagged this as UNVERIFIED).
  - [x] 8.2 Implement `map_thread(raw) -> Thread` based on the confirmed shape; do not hard-code an assumed array field until confirmed.
  - [x] 8.3 Write unit tests against the captured fixture: `root` is the subject tweet, self-thread tweets assembled in order.
  - _Requirements: R3.1, R3.2_

- [x] 9. FxEmbedBackend (login-free)
  - Implement `FxEmbedBackend` wiring `FxEmbedClient` + `map_api_tweet` + `map_thread`: `fetch_tweet`, `fetch_user_profile`; `capabilities` returns `{TWEET, USER_PROFILE}`; `fetch_user_timeline` raises `CapabilityError`.
  - Write unit tests including the `CapabilityError` gate.
  - _Requirements: R3.1, R3.2, R3.3, R4.1, R11.1_

- [x] 10. Output writers + per-target pathing
  - Implement `output/pathing.py` `target_subdir`, and `JsonWriter`, `ImageDownloader` (url as-is; media-basename filenames), `VideoUrlListWriter` (video.url only, no download), `ArchiveBotUrlListWriter`.
  - Write unit tests: JSON structure; image filename derivation + collision index; video URL list format; ArchiveBot list format; per-target subdir naming.
  - _Requirements: R1.1, R1.2, R7.1, R7.2_

- [x] 11. Archiver orchestrator + backend selection
  - Implement `archiver.py`: `select_backend`, `Archiver.archive_tweet` (single fail-fast), `archive_user_profile`, and `archive_user_timeline` (batch record-and-continue + `FailureSummary`).
  - Write unit tests for single-target fail-fast, batch continue + summary, and `select_backend` choosing FxEmbed when no cookies.
  - _Requirements: R10.1, R10.2, R10.3, R11.2, R11.3_

- [x] 12. CLI + login-free full-chain integration
  - Implement `cli.py` (args: target, `-o`, `--cookies`, `--limit`); wire the UserTarget dispatch (profile + R4.2/US-5 notice) and `--limit` semantics.
  - Write an integration test: `TweetTarget` -> four artifacts via a mocked `FxEmbedClient` seeded from fixtures; and the no-cookie timeline notice with non-zero exit.
  - **Milestone: the login-free MVP is runnable and demonstrable end to end.**
  - _Requirements: R1.1, R1.2, R2, R3, R4.2, R12.4_

- [x] 13. Probe + video mapping/output verification
  - [x] 13.1 Probe: capture a real video tweet to `test/spike-samples/video-tweet.json` (none captured during spike).
  - [x] 13.2 Verify `map_api_tweet` populates `Video` (single direct mp4 `url`, `type` video|gif, `format`) and `VideoUrlListWriter` records it without downloading.
  - _Requirements: R7.2, R7.3_

- [x] 14. Backoff policy (enhanced-mode safeguards)
  - Implement `BackoffPolicy`: randomized 1-3s delay, per-account 15-min soft cap, 429 exponential backoff + cooldown, single concurrency, early-stop on empty pages / error rate.
  - Write unit tests: delay bounds, 429 backoff/cooldown transition, early-stop conditions.
  - _Requirements: R6.1, R6.2, R6.3, R6.4, R6.5_

- [x] 15. Probe + TwscrapeBackend (enhanced, HIGH RISK / UNVERIFIED)
  - [x] 15.1 Probe: with a disposable-account cookie, capture a real twscrape tweet object shape to `test/spike-samples/twscrape-tweet.json` (design flagged UNVERIFIED). If no cookie is available, keep this path experimental and its integration test skipped-by-default.
  - [x] 15.2 Implement `TwscrapeBackend` (cookie-only load of auth_token + ct0; no password login) and `map_twscrape_tweet(obj) -> Tweet`; `capabilities` returns `{USER_TIMELINE}`; enforce read-only (no like/follow/post) and wire `BackoffPolicy`.
  - [x] 15.3 Write unit tests: `MissingCookieError` when auth_token/ct0 absent; timeline mapping against the captured sample (mocked twscrape client); backoff invoked per request.
  - _Requirements: R5.1, R5.2, R5.3, R5.4, R6.6_

- [x] 16. Documentation and final verification gate
  - Write the English README: usage, login-free vs enhanced modes, compliance/risk warnings (ToS, disposable accounts, read-only cookies), protected-accounts limitation, and Archive-Team handover notes.
  - Run the full `pytest` suite and lint; fix any failures.
  - _Requirements: R1.3, R12.6_

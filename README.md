# X-Archiver

[![CI](https://github.com/libering/x-archiver/actions/workflows/ci.yml/badge.svg)](https://github.com/libering/x-archiver/actions/workflows/ci.yml)

X-Archiver is an MVP command-line tool built for the Archive Team to verify
whether public content on **X** (formerly Twitter) can still be scraped and
archived in 2026, despite X's aggressive anti-scraping measures. It is a
feasibility prototype, not a production crawler.

For **each target** it produces four archival artifacts:

1. **Structured JSON metadata** — the tweet / thread / profile modelled from the
   live FxEmbed schema.
2. **Original-resolution images** — downloaded verbatim from the returned URL
   (already `?name=orig`), never re-scaled.
3. **A video URL list** — plain text; video links are **recorded, not
   downloaded** (video download is out of MVP scope).
4. **An ArchiveBot URL list** — plain text, ready to feed to ArchiveBot via
   `!ao < file`.

All four artifacts are written into a **per-target subdirectory** named after
the tweet id (for a tweet target) or the screen name (for a user target).

> **Status:** the login-free FxEmbed path, including user timelines, is the
> demonstrable MVP and is implemented and tested. User timelines currently fail
> often because of an upstream FxEmbed problem, see
> [Known limitations](#known-limitations). The enhanced twscrape path
> (cookies, for more than the login-free limits) is **experimental and
> unverified** — see [Enhanced mode](#enhanced-mode-optional).

---

## Modes at a glance

| | Login-free mode (default) | Enhanced mode (optional) |
|---|---|---|
| Backend | FxEmbed / fxtwitter public API | twscrape |
| Credentials | none | read-only cookies (`auth_token` + `ct0`) |
| Single tweet + author self-thread | yes | — |
| User profile | yes | — |
| User **timeline** | yes (default 100 Tweets) | yes (more than the login-free limits) |
| Risk | low | high (account may be limited/banned) |
| Verification status | verified, tested | experimental / unverified |

### Capability matrix

| Capability | Login-free (FxEmbed) | Enhanced (twscrape) |
|---|---|---|
| Single tweet | **verified (live network)** | n/a |
| Author self-thread (v2 `/2/thread/:id`) | **verified (live network)** | n/a |
| User profile | **verified (live network)** | n/a |
| Original-resolution images | **verified (live network)** | code ready |
| Video URL list (no download) | **verified** | code ready |
| ArchiveBot URL list | **verified** | code ready |
| User timeline | yes (default 100 Tweets, `--limit`, `--with-replies`) | **code ready, NOT live-verified** |

> "code ready, NOT live-verified" = implemented and unit-tested with fakes, but
> never run against the live network (no disposable-account cookie). The Archive
> Team production claim is the **login-free path only**.

### Sample run log (login-free, live network)

```
# text-only tweet
$ x-archiver "https://x.com/jack/status/20" -o out
INFO: GET https://api.fxtwitter.com/2/thread/20 "200 OK"
exit code: 0            # out/20/ -> metadata.json, video-urls.txt, archivebot-urls.txt

# image tweet + self-thread (original image really downloaded)
$ x-archiver "https://x.com/BarackObama/status/896523232098078720" -o out
INFO: GET https://api.fxtwitter.com/2/thread/896523232098078720 "200 OK"
INFO: GET https://pbs.twimg.com/media/DHEXH7RV0AAUwKj.jpg?name=orig "200 OK"
exit code: 0            # out/896.../ -> + DHEXH7RV0AAUwKj.jpg (~93 KB)

# user target without cookies -> profile + timeline (default 100 Tweets)
$ x-archiver "@jack" -o out
exit code: 0            # out/jack/ -> profile and timeline artifacts
```

---

## Requirements

- **Python 3.11+** (developed and verified on **Python 3.13**), in a
  **project-local virtual environment**.
- Runtime dependencies: `httpx`, `twscrape`.
- Development tools: `pytest`, `ruff`.

## Setup

See [docs/venv-setup.md](docs/venv-setup.md) for the full project-local virtual
environment instructions (Windows PowerShell and macOS/Linux). In short:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

---

## Usage

```
x-archiver <target> [-o OUTPUT_DIR] [--cookies cookies.json] [--limit N]
```

Run `x-archiver --help` for the built-in help.

> **Quote the target in PowerShell.** Share links carry `&` (e.g. `?t=...&s=20`) and handles start with `@`; PowerShell treats both
> specially, so an unquoted target fails before the tool even starts (`The ampersand (&) character is not allowed`).
> Write `x-archiver "https://x.com/user/status/123?t=abc&s=20"` and `x-archiver "@user"`.

### Arguments

| Argument | Meaning |
|---|---|
| `<target>` | What to archive. Accepts several forms (see below). |
| `-o`, `--output DIR` | Output directory for artifacts (default: `out`). |
| `--cookies PATH` | Path to a `cookies.json` file. Providing this **switches on enhanced mode**, which is optional and only needed for more than the login-free limits. |
| `--include-video` | Also add video/GIF direct URLs to the ArchiveBot list. **Off by default** because video files are large; the URLs are always recorded in `video-urls.txt`, and no video is ever downloaded by this tool. |
| `--include-links` | Also add the links written in the tweets (and in the tweet they quote) to the ArchiveBot list, as expanded URLs, never `t.co`. **Off by default**; the links are always in `metadata.json`. Shortened links (for example `bbc.in`) are listed as the API expanded them and are **not resolved**. Nothing is ever fetched from them. |
| `--limit N` | Maximum number of timeline Tweets to fetch. Default: 100 in login-free mode. Must be 1 or more; 0 or a negative number fails before any request. Ignored (with an info log) for a tweet target. |
| `--with-replies` | Include the user's replies in the timeline. Off by default. |

### Accepted target forms

| Input form | Resolves to | Example |
|---|---|---|
| `x.com` / `twitter.com` status URL | tweet target | `https://x.com/jack/status/20` |
| Raw numeric tweet id | tweet target | `20` |
| `@handle` | user target | `@jack` |
| Bare handle | user target | `jack` |

If the input matches no supported form, the tool fails fast with a clear logged
reason identifying the unsupported input.

### What each mode produces

- **Tweet target (login-free):** fetches the single tweet via `/status/:id` and
  the author self-thread via the thread endpoint, then writes the four artifacts
  into `<output>/<tweet_id>/`.
- **User target, no cookies (login-free):** fetches the **user profile** via
  `/:screen_name` and then the **timeline** page by page, and writes everything
  into `<output>/<screen_name>/`. The default is 100 Tweets; change it with
  `--limit N`. Replies are left out unless you pass `--with-replies`. Reposts
  are recorded, with the reposting account in the `reposted_by` field. Paging
  waits a random 1-3 s between requests. If a later page fails, the Tweets
  already collected are kept and the failure goes in the summary.
- **User target, with `--cookies` (enhanced):** fetches the user timeline via
  twscrape and aggregates the timeline into a single `<output>/<screen_name>/`
  subdirectory (one JSON file for all tweets, an `images/` subfolder, one video
  URL list, one ArchiveBot list). Per-item failures are recorded and the run
  continues; a failure summary is printed at the end.

### Examples

```bash
# Login-free: archive a single tweet + its author self-thread
x-archiver https://x.com/jack/status/20 -o out

# Login-free: archive a user profile and its latest 100 Tweets.
# Quote the handle: in PowerShell an unquoted @name is the splatting operator and
# expands to nothing. A bare handle without @ also works.
x-archiver "@jack" -o out

# Login-free: archive up to 300 Tweets, replies included
x-archiver "@jack" --limit 300 --with-replies -o out

# Enhanced (optional): more than the login-free limits (needs disposable-account cookies)
x-archiver jack --cookies cookies.json --limit 200 -o out
```

---

## Login-free mode (default)

The default mode uses only the **FxEmbed / fxtwitter** public API
(`api.fxtwitter.com`, no API key). Every request carries an identifying
User-Agent for the X-Archiver application.

Capabilities:

- single **tweet**,
- the author **self-thread**,
- a **user profile**, and
- a paginated **user timeline** (default 100 Tweets, `--limit`, `--with-replies`).

For a single tweet, if FxEmbed fails (HTTP 5xx, a connection or timeout error, or
a 429 that persists after retries), the tool falls back to
`cdn.syndication.twimg.com`. A 404, a private tweet or a tombstone is a real
answer and does not trigger the fallback. Every Tweet in `metadata.json` has a
`fetch_source` field: `fxembed`, `syndication` or `twscrape`. The syndication
endpoint returns one tweet only, so the **thread is not fetched** on fallback.

Response codes are handled distinctly: `200` success, `401` private tweet,
`404` not found, `500` upstream API failure, and `404` with a null / tombstone
tweet is treated as **deleted**.

## Enhanced mode (optional)

Enhanced mode is optional. You switch it on with `--cookies cookies.json`. It
fetches a user's timeline through `twscrape`, using the `auth_token` and `ct0`
cookies read-only.

Pacing in this path is basic:

- a random 1-3 s delay between tweets,
- a soft cap of 50 tweets per 15-minute window (the defaults), one request at a
  time,
- no HTTP 429 handling. `twscrape` doesn't expose response codes to this
  backend, so there is no backoff and no account cooldown here.

`BackoffPolicy` also has an early-stop check for empty pages and a high error
rate, and it's unit-tested. The backend always passes it zero for both, though,
so it never ends a run early. Treat that part as a stub.

Don't forget: this path has never been run against live X. It was written from
the field names of the installed `twscrape` package, and its sample
(`test/spike-samples/twscrape-tweet.json`) is synthetic, not a capture. We
never got a working disposable-account cookie (the one fresh account we tried
was suspended within days). The integration test is skipped unless you set
`RUN_TWSCRAPE_IT=1` and point `X_ARCHIVER_TWSCRAPE_COOKIE` at a real
`cookies.json`. Until someone does that, consider it a sketch.

---

## Compliance and risk warnings

Please read before using this tool.

- **X Terms of Service risk.** Scraping X may violate its ToS. Using enhanced
  mode in particular carries a real risk of the account being **rate-limited or
  banned**. You accept that risk when you run it.
- **Use DISPOSABLE accounts only.** Never use a personal or important account
  for enhanced mode. Use a throwaway account you can afford to lose.
- **Cookies are READ-ONLY.** Enhanced mode loads only `auth_token` and `ct0`
  from your `cookies.json` and uses them read-only.
- **No password login.** The tool never accepts a password. Credentials are
  supplied **only** by importing an existing `cookies.json`. A `cookies.json`
  missing `auth_token` or `ct0` fails fast with a clear reason.
- **No write operations.** The tool never likes, follows, posts, or performs any
  other write action anywhere.
- **Video is URL-only.** Video files are **not** downloaded; only the direct
  video URL is recorded in the video URL list.
- **Images at original resolution.** Images are downloaded using the returned
  URL as-is (already `?name=orig`); the tool never re-appends `:orig`.

### Protected-accounts limitation

Fetching **protected (private) accounts** is **out of MVP scope**. The tool does
not attempt to bypass protection. A private tweet returns a distinct
"private" error rather than being archived.

---

## Archive-Team handover notes

Notes for whoever picks this prototype up next.

**Feeding ArchiveBot — and why this is a Python tool, not a Lua grab script.**

Archive Team's grab scripts (Seesaw / Warrior, written in Lua for wget-lua /
wpull) are *extraction rules* for an engine that can already fetch the target
URL. For X that engine fails at step one: an unauthenticated `wget` of
`x.com/.../status/123` only returns the login wall, not the tweet. X-Archiver
exists to do the one thing those Lua scripts cannot — resolve X-specific content
(via FxEmbed / twscrape) into concrete, directly-fetchable URLs. The two layers
are upstream/downstream, not the same layer, so **this tool is not, and should
not be, rewritten in Lua** (there is no FxEmbed/twscrape equivalent in that
ecosystem). The integration contract is a **data hand-off (a URL list)**, not a
shared language.

The hand-off artifact is the per-target `archivebot-urls.txt` — one URL per
line (tweet permalinks + original-resolution media URLs), feedable directly:

```
# 1) resolve X content into a URL list (login-free, no credentials)
x-archiver "https://x.com/jack/status/20" -o out

# 2) hand the list to ArchiveBot, which fetches those URLs into WARC
!ao < out/20/archivebot-urls.txt
```

So X-Archiver produces the URLs; ArchiveBot (its own Lua/pipeline) stores them
as WARC. If a future product phase wants a Seesaw grab script, that would be a
thin Lua shim calling this tool as an external resolver — still not a port of
the whole tool. Scaling / distribution / WARC remain out of MVP scope (see
below) and should reuse Archive Team's existing recursive-grab / Warrior /
tracker infrastructure.

**Out of scope for this MVP** (deliberately not built):

- scaling / distribution / deduplication / incremental crawling,
- Seesaw grab script / Warrior / tracker integration,
- WARC packaging,
- the official paid API,
- search / hashtag scraping,
- **video file download** (URLs are recorded only),
- **password login** (cookie import only).

**Findings and caveats discovered during implementation:**

- **Enhanced twscrape path is experimental / unverified.** No disposable-account
  cookie was available, so the timeline path was written against a synthetic
  sample and its integration test is **skipped by default**. Verify it against a
  live disposable account before relying on it.
- **`/2/thread` endpoint correction.** The legacy `/status/:id/thread` route
  returns the same single-tweet envelope as `/status/:id` and **discards** the
  self-thread array. The multi-tweet self-thread is exposed by the modern
  `/2/thread/{id}` route, which returns a `{ code, message, status, thread[],
  author }` shape. The thread mapper was built against that confirmed shape.
- **Video formats / variants arrays.** The live API responses for video tweets
  can carry richer `formats` / `variants` arrays. The MVP intentionally models a
  video as a **single direct mp4 URL** (with `type` = `video` | `gif`) and does
  not model the multi-bitrate arrays. A future phase that actually downloads
  video will need to model them.
- **Placeholder fields.** `quote`, `poll`, `external`, and `mosaic` are retained
  as raw placeholder fields on the model without full processing — hooks for a
  future phase.

### Known limitations

For Archive Team evaluation, the archival-completeness gaps are stated plainly:

- **Not WARC; will not replay at the Wayback Machine.** This tool fetches data
  from `api.fxtwitter.com`, not `x.com` itself, and emits structured data +
  media/tweet URLs — not a WARC capture of the original pages. It is a
  content-discovery / resolver layer, not an archiving layer: it turns tweets
  that are invisible to an unauthenticated crawler into concrete URLs that a
  WARC-capable tool (e.g. ArchiveBot) can then grab for WBM-grade playback.
- **What an unauthenticated crawler can and cannot get.** A plain HTTP fetch
  of a single post URL or a profile page does return content without login
  (a 2026 test by twitterapi.io, a paid-API vendor: 30 of 30 post links and 10
  of 10 profiles loaded, about five recent original posts per profile and no
  reposts; the vendor has since shut down, so this links to an
  [archived copy](https://web.archive.org/web/2026/https://twitterapi.io/blog/twitter-web-viewer)).
  Replies, media and
  search tabs redirect to the login screen, and a post page carries only a
  few replies. The `cdn.syndication.twimg.com` single-tweet endpoint also
  exists but is incomplete and unreliable under load. This tool packages those
  scattered paths into one structured result; it does not make
  full reply threads available without login.
- **Enhanced user timeline is not live-verified** (twscrape path; needs a
  disposable-account cookie). The login-free path is the production claim.
- **FxEmbed single-point dependency.** The login-free path relies solely on
  `api.fxtwitter.com`, which proxies X behind account pools (like the former
  Nitter) and may be C&D'd or silently fail. On failure the tool reports a clear
  error and exits non-zero; the backend is pluggable so an alternative
  (e.g. vxTwitter, self-hosted FxEmbed) can be added later. No second login-free
  backend ships in the MVP by design. Only single tweets fall back to
  `cdn.syndication.twimg.com`; threads, profiles and timelines have no fallback.
  "Login-free" means you don't log in. FxEmbed itself uses its own X accounts
  for profiles, threads and timelines.
- **User timelines are flaky right now, upstream.** Since 2026-12-10 FxEmbed's
  `/2/profile/:handle/statuses` has been failing for many accounts
  ([FxEmbed#2850](https://github.com/FxEmbed/FxEmbed/issues/2850), still open).
  On 2026-12-25, through a VPN, 2 of 8 requests (jack and NASA) succeeded; the failures were
  HTTP 500 after about 4.3 s. A run of `x-archiver "@jack"` can work one minute
  and exit non-zero the next. Single tweets and threads weren't affected in the
  same test.
- **Replies by others are not fully captured** — only the author self-thread.
- **X Articles are only partly captured.** The title, dates, a plain-text version of
  the text blocks and the cover image are saved, and the full original content is
  kept in `metadata.json`. Media and tweets embedded inside the article are not
  downloaded, so the plain-text version is not the whole article.
- **A reply is archived together with the tweet it replies to**, which may be by
  another author, so the output can include more than the author's own thread.
- **A long self-thread may come back incomplete.** FxEmbed returns a window of the
  thread around the tweet you ask for, not necessarily the whole thread (one test
  thread returned 31 tweets from its first tweet but 41 from its last). To get a
  long thread in full, pass the URL of its last tweet and check the count.
- **Shortened links are not resolved.** Links in a tweet are listed as the API
  expanded them, and a link such as `bbc.in/...` is a shortener, not the final page.
  Following shorteners means requesting arbitrary third-party hosts, which this tool
  does not do; resolving them is what Archive Team's
  [URLTeam](https://wiki.archiveteam.org/index.php/URLTeam) project is for.
- **Video thumbnails are saved, videos are not.** Each video/GIF's still-frame
  thumbnail is downloaded next to the other images (it is not added to the
  ArchiveBot list). Media embedded from another site, such as a YouTube player, is
  recorded as a URL in `video-urls.txt` only; it is neither downloaded nor added to
  the ArchiveBot list.
- **Link cards are saved as a scaled preview only.** The preview image of a link
  card is downloaded (it is a smaller preview, not an original), but the page the
  card points to is not archived. Polls are kept as raw data and not processed.
- **No search / hashtag, no protected (private) accounts, no video file
  download** (video URLs are recorded for later fetching).
- **FxEmbed cache** may serve slightly stale counts/fields.

---

## Documentation

- [docs/venv-setup.md](docs/venv-setup.md): project-local venv setup.

## Testing

```bash
pip install -e ".[dev]"
ruff check .
pytest
```

CI runs the same two commands on Python 3.11 and 3.13, on Linux and Windows.

Last full local run (2026-12-24, Python 3.13.1, Windows): 341 passed, 4 skipped,
about 70 seconds, and `ruff check` clean.

Almost all of it runs offline. HTTP is mocked at the transport level
(`httpx.MockTransport`), so parsing, mapping and file writing run for real, and
the tests check what ends up in the output rather than whether a mock was
called. The JSON samples in `test/spike-samples/` are API responses saved while
building the tool, except `twscrape-tweet.json`, which is synthetic.

Four tests are skipped unless you opt in:

- `RUN_LIVE_IT=1 pytest test/integration/test_live_login_free.py` runs three
  tests against the live FxEmbed and syndication endpoints. They depend on
  specific third-party accounts and tweets, so a failure there can mean the
  content changed and not the code. The timeline one will also fail while
  FxEmbed#2850 is open.
- `RUN_TWSCRAPE_IT=1` plus `X_ARCHIVER_TWSCRAPE_COOKIE=<path>` runs the
  enhanced-mode test. Nobody has run it yet.

Live check by hand, on the same day and without a VPN: `x-archiver
https://x.com/jack/status/20` and `x-archiver
https://x.com/BarackObama/status/896523232098078720` both exited cleanly. The
second one wrote `metadata.json`, the URL lists and the original JPG (94,820
bytes). The three live pytest tests were not part of that check.

## License

MIT

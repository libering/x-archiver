"""Command-line entry point wiring the login-free full chain (R2, R4.2, R12).

This module is the thin *composition root* of the tool: it parses arguments,
resolves the raw input into a structured ``Target`` (R2), selects a backend by
cookie presence (R11.2), and dispatches to the ``Archiver`` orchestrator. It
holds no fetch or serialization logic of its own — that lives in the resolver,
the backends, and the writers — so the CLI stays a small, testable glue layer.

The single behavioural subtlety it owns is the R3.3 / R4.2 / US-5 interaction
for a ``UserTarget`` without cookies: rather than crash or silently do nothing,
it still delivers the login-free *profile* artifact the FxEmbed backend can
produce, then prints a clear notice that *timeline* fetching needs Enhanced_Mode
and exits non-zero (R4.2). ``--limit`` applies only to a real timeline fetch;
for a tweet or a login-free profile it is ignored with a one-line info log
(design "--limit semantics"), not treated as an error.

Error handling is fail-fast for single Targets (R10.1): any ``ArchiverError``
(including ``UnsupportedInputError``) is caught at the top level, logged to
stderr with a clear reason, and turned into a non-zero exit code — never a bare
traceback. Exit codes are small integers so shell callers and tests can assert
them precisely.
"""

import argparse
import logging
import sys

from x_archiver.archiver import Archiver, Writers, select_backend
from x_archiver.errors import ArchiverError
from x_archiver.target_resolver import (
    Target,
    TargetResolver,
    TweetTarget,
    UserTarget,
)

# Program name surfaced in ``--help`` and matching the console script (R12).
PROG_NAME = "x-archiver"

# Default output directory when ``-o/--output`` is omitted; a relative dir keeps
# artifacts beside the invocation without assuming any absolute layout.
DEFAULT_OUTPUT_DIR = "out"

# Explicit, documented exit codes so callers and tests can discriminate outcomes
# rather than only "zero vs non-zero".
EXIT_OK = 0
EXIT_ERROR = 1  # a fail-fast ArchiverError (bad input, fetch failure) (R10.1)
EXIT_TIMELINE_NEEDS_ENHANCED = 2  # UserTarget timeline without cookies (R4.2)

_LOGGER = logging.getLogger("x_archiver")


def main(argv: list[str] | None = None) -> int:
    """Parse ``argv``, run the archive, and return a process exit code.

    ``argv`` defaults to ``sys.argv[1:]`` so the thin console entry can call
    ``sys.exit(main())`` while tests pass an explicit list. Every ``ArchiverError``
    (resolution or fetch) is caught here and mapped to a non-zero code with a
    clear stderr reason, so the CLI never leaks a raw traceback (R10.1).
    """
    _configure_logging()
    parser = _build_parser()
    args = parser.parse_args(argv)

    resolver = TargetResolver()
    try:
        target = resolver.resolve(args.target)
        backend = select_backend(cookies_path=args.cookies)
        archiver = Archiver(
            backend,
            args.output,
            Writers.default(),
            include_video_urls=args.include_video,
            include_links=args.include_links,
        )
        return _dispatch(archiver, target, args)
    except ArchiverError as error:
        # Fail fast for a single Target: log a clear reason and exit non-zero
        # (R10.1). Covers UnsupportedInputError and every fetch-time failure.
        _LOGGER.error("%s", error)
        return EXIT_ERROR


def _build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for the four supported options.

    Positional ``target`` accepts any form the ``TargetResolver`` understands
    (URL, raw id, ``@handle``, bare handle). ``--cookies`` is what flips the tool
    into Enhanced_Mode (R5.1); ``--limit`` bounds a timeline fetch only.
    """
    parser = argparse.ArgumentParser(
        prog=PROG_NAME,
        description=(
            "Archive public X (Twitter) content: a tweet + author self-thread, "
            "or a user profile (login-free) / timeline (enhanced, with cookies)."
        ),
    )
    parser.add_argument(
        "target",
        help="A tweet URL/id or a user @handle/handle to archive.",
    )
    parser.add_argument(
        "-o",
        "--output",
        default=DEFAULT_OUTPUT_DIR,
        metavar="DIR",
        help=f"Output directory for artifacts (default: {DEFAULT_OUTPUT_DIR}).",
    )
    parser.add_argument(
        "--cookies",
        default=None,
        metavar="PATH",
        help="Path to cookies.json to enable enhanced (timeline) mode.",
    )
    parser.add_argument(
        "--include-video",
        action="store_true",
        help=(
            "Also add video/GIF direct URLs to the ArchiveBot list. Off by default "
            "because video files are large; they are always in the video URL list."
        ),
    )
    parser.add_argument(
        "--include-links",
        action="store_true",
        help=(
            "Also add the links written in the tweets (expanded, not t.co) to the "
            "ArchiveBot list. Off by default; they are always in metadata.json. "
            "Shortened links are not resolved."
        ),
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        metavar="N",
        help="Maximum number of timeline tweets to fetch (enhanced mode only).",
    )
    return parser


def _dispatch(archiver: Archiver, target: Target, args: argparse.Namespace) -> int:
    """Route a resolved ``Target`` to the correct archive path and exit code.

    A ``TweetTarget`` always takes the single-tweet path (``--limit`` ignored).
    A ``UserTarget`` splits on cookie presence: with cookies it fetches the
    timeline; without cookies it delivers the profile artifact and returns the
    R4.2 enhanced-mode notice code. Kept small by delegating each arm to a
    dedicated helper so no function exceeds the size cap.
    """
    if isinstance(target, TweetTarget):
        return _dispatch_tweet(archiver, target, args)
    if isinstance(target, UserTarget):
        return _dispatch_user(archiver, target, args)
    # Fail fast on an unexpected Target shape rather than guessing (R10.4).
    raise TypeError(f"Unsupported target type: {type(target).__name__}")


def _dispatch_tweet(
    archiver: Archiver, target: TweetTarget, args: argparse.Namespace
) -> int:
    """Archive a single tweet + self-thread; ``--limit`` is ignored here.

    A tweet fetches a single bounded object, so ``--limit`` does not apply; per
    the design it is ignored with a one-line info log (not an error).
    """
    if args.limit is not None:
        _LOGGER.info("--limit is ignored for a tweet target (single object).")
    archiver.archive_tweet(target)
    return EXIT_OK


def _dispatch_user(
    archiver: Archiver, target: UserTarget, args: argparse.Namespace
) -> int:
    """Archive a user: timeline with cookies, else profile + R4.2 notice.

    With cookies present this is Enhanced_Mode: fetch the timeline (honouring
    ``--limit``) and print the failure summary if any items failed. Without
    cookies it delivers the login-free profile artifact (R3.3) and returns the
    enhanced-mode notice path (R4.2), delegated to keep this function small.
    """
    if args.cookies:
        return _archive_timeline(archiver, target, args.limit)
    return _archive_profile_with_notice(archiver, target, args.limit)


def _archive_timeline(
    archiver: Archiver, target: UserTarget, limit: int | None
) -> int:
    """Fetch a user's timeline (Enhanced_Mode) and report any batch failures.

    The batch run records per-item failures and continues (R10.2); its summary
    is printed to stderr at the end so the user sees exactly which items failed
    (R10.3). A run with failures still exits non-zero so shell callers notice.
    """
    summary = archiver.archive_user_timeline(target, limit)
    if summary.has_failures():
        print(
            "Some timeline items failed:\n" + summary.report(),
            file=sys.stderr,
        )
        return EXIT_ERROR
    return EXIT_OK


def _archive_profile_with_notice(
    archiver: Archiver, target: UserTarget, limit: int | None
) -> int:
    """Deliver the login-free profile artifact, then the R4.2 notice (US-5).

    A ``UserTarget`` without cookies cannot yield a timeline in Login_Free_Mode,
    but the FxEmbed backend *can* fetch the user profile (R3.3). So we write the
    profile artifact first, then print a clear, actionable notice that timeline
    fetching requires Enhanced_Mode and exit non-zero (R4.2 / US-5) — no crash,
    no silent failure. The profile fetch is not treated as the failed timeline
    request. ``--limit`` is ignored for the bounded profile object.
    """
    if limit is not None:
        _LOGGER.info("--limit is ignored for a login-free profile (single object).")
    archiver.archive_user_profile(target)
    print(
        "Timeline fetching requires enhanced mode. The user profile was archived; "
        "to fetch this user's timeline, provide --cookies cookies.json.",
        file=sys.stderr,
    )
    return EXIT_TIMELINE_NEEDS_ENHANCED


def _configure_logging() -> None:
    """Configure a minimal stderr logger once, idempotently.

    Uses ``logging.basicConfig`` so repeated ``main`` calls (as in tests) do not
    stack handlers; the level is INFO so the ``--limit`` info notes and error
    reasons are both visible.
    """
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")


if __name__ == "__main__":  # pragma: no cover - thin console shim
    sys.exit(main())

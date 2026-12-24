"""Command-line entry point wiring the login-free full chain (R2, R12).

This module is the thin *composition root* of the tool: it parses arguments,
resolves the raw input into a structured ``Target`` (R2), selects a backend by
cookie presence (R11.2), and dispatches to the ``Archiver`` orchestrator. It
holds no fetch or serialization logic of its own — that lives in the resolver,
the backends, and the writers — so the CLI stays a small, testable glue layer.

Every ``UserTarget`` (with or without cookies) is routed to the timeline path:
login-free it uses the FxEmbed profile-statuses route, with cookies it uses
Enhanced_Mode. ``--limit`` must be a positive integer and applies only to a
timeline fetch; for a tweet it is ignored with a one-line info log.
``--with-replies`` also includes replies in the login-free timeline.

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
        backend = select_backend(cookies_path=args.cookies, with_replies=args.with_replies)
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
    """Build the argument parser for the supported options.

    Positional ``target`` accepts any form the ``TargetResolver`` understands
    (URL, raw id, ``@handle``, bare handle). ``--cookies`` is what flips the tool
    into Enhanced_Mode (R5.1); ``--limit`` bounds a timeline fetch only.
    """
    parser = argparse.ArgumentParser(
        prog=PROG_NAME,
        description=(
            "Archive public X (Twitter) content: a tweet + author self-thread, "
            "or a user's timeline (login-free by default; --cookies for enhanced mode)."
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
        help="Path to cookies.json to enable enhanced mode.",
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
    _add_timeline_options(parser)
    return parser


def _add_timeline_options(parser: argparse.ArgumentParser) -> None:
    """Add the timeline-only options (``--limit``, ``--with-replies``)."""
    parser.add_argument(
        "--limit",
        type=_positive_int,
        default=None,
        metavar="N",
        help=(
            "Maximum number of timeline tweets to fetch; must be a positive "
            "integer (default: 100 login-free)."
        ),
    )
    parser.add_argument(
        "--with-replies",
        action="store_true",
        help="Also include the user's replies in the login-free timeline.",
    )


def _dispatch(archiver: Archiver, target: Target, args: argparse.Namespace) -> int:
    """Route a resolved ``Target`` to the correct archive path and exit code.

    A ``TweetTarget`` always takes the single-tweet path (``--limit`` ignored).
    A ``UserTarget`` always fetches the timeline, with or without cookies. Kept
    small by delegating each arm to a dedicated helper.
    """
    if isinstance(target, TweetTarget):
        return _dispatch_tweet(archiver, target, args)
    if isinstance(target, UserTarget):
        return _dispatch_user(archiver, target, args)
    # Fail fast on an unexpected Target shape rather than guessing (R10.4).
    raise TypeError(f"Unsupported target type: {type(target).__name__}")


def _dispatch_tweet(archiver: Archiver, target: TweetTarget, args: argparse.Namespace) -> int:
    """Archive a single tweet + self-thread; ``--limit`` is ignored here.

    A tweet fetches a single bounded object, so ``--limit`` does not apply; per
    the design it is ignored with a one-line info log (not an error).
    """
    if args.limit is not None:
        _LOGGER.info("--limit is ignored for a tweet target (single object).")
    archiver.archive_tweet(target)
    return EXIT_OK


def _dispatch_user(archiver: Archiver, target: UserTarget, args: argparse.Namespace) -> int:
    """Archive a user's timeline, honouring `--limit` (R1.1, R3.1).

    Login-free and enhanced modes share this path; the backend chosen by
    `select_backend` decides how the timeline is fetched.
    """
    if args.cookies and args.with_replies:
        _LOGGER.info(
            "--with-replies applies to the login-free timeline only; ignored with --cookies."
        )
    return _archive_timeline(archiver, target, args.limit)


def _archive_timeline(archiver: Archiver, target: UserTarget, limit: int | None) -> int:
    """Fetch a user's timeline and report any batch failures.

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


def _positive_int(value: str) -> int:
    """argparse type: parse `value` as an integer >= 1, else raise a clear error."""
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"invalid integer: {value!r}") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"--limit must be a positive integer (got {number})")
    return number


def _configure_logging() -> None:
    """Configure a minimal stderr logger once, idempotently.

    Uses ``logging.basicConfig`` so repeated ``main`` calls (as in tests) do not
    stack handlers; the level is INFO so the ``--limit`` info notes and error
    reasons are both visible.
    """
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")


if __name__ == "__main__":  # pragma: no cover - thin console shim
    sys.exit(main())

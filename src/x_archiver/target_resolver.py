"""Target normalization: varied user input -> a structured ``Target`` (R2).

The CLI accepts a tweet in several common forms (an x.com/twitter.com URL, a
raw numeric id) and a user in two forms (``@handle`` or a bare handle). This
module collapses that variety into exactly two frozen value types — a
``TweetTarget`` (a tweet id) or a ``UserTarget`` (a screen name) — so the rest
of the pipeline never re-parses raw text. Frozen dataclasses make a resolved
Target an immutable, hashable value safe to pass around and use in paths.

Resolution is deliberately strict and fail-fast (R2.3): anything that does not
match a supported shape raises ``UnsupportedInputError`` with a reason naming
the offending input, rather than guessing. The ``/status/<digits>`` check runs
before the bare-digit and handle checks because a URL is the most specific
shape; a bare all-digit string is a tweet id, and only then is a handle
considered.
"""

import re
from dataclasses import dataclass

from x_archiver.errors import UnsupportedInputError

# ASCII digits only: ``\d`` would also accept other Unicode digits (e.g. Arabic-
# Indic), which must not become a tweet id or an output directory name.
# A tweet URL/path carries the id in a ``/status/<digits>`` segment. Match the
# segment anywhere in the string so both full URLs and bare paths resolve, and
# capture the trailing digit run (ignoring any ``?query``/``#fragment`` suffix).
_STATUS_ID_RE = re.compile(r"/status(?:es)?/([0-9]+)")

# A raw tweet id is an unadorned run of digits.
_TWEET_ID_RE = re.compile(r"^[0-9]+$")

# An X handle is 1-15 chars of ASCII letters, digits, or underscore. The
# optional leading ``@`` is stripped before this pattern is applied.
_HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")


@dataclass(frozen=True)
class TweetTarget:
    """A resolved single-tweet objective, identified by its numeric id."""

    tweet_id: str


@dataclass(frozen=True)
class UserTarget:
    """A resolved user objective, identified by its screen name (no ``@``)."""

    screen_name: str


# A Target is exactly one of the two resolved shapes (R2.1, R2.2).
Target = TweetTarget | UserTarget


class TargetResolver:
    """Normalize a raw input string into a structured ``Target`` (R2).

    Stateless: a single instance can resolve any number of inputs. Kept as a
    class (rather than a bare function) so it fits the pluggable-component
    style of the surrounding design and can gain configuration later without a
    call-site change.
    """

    def resolve(self, raw_input: str) -> Target:
        """Return the ``Target`` for ``raw_input`` or fail fast (R2.1-R2.3).

        Order matters: a ``/status/<digits>`` URL or path is the most specific
        shape and is checked first, then a bare tweet id, then a handle. No
        match raises ``UnsupportedInputError`` naming the input (R2.3).
        """
        candidate = raw_input.strip()
        if not candidate:
            raise UnsupportedInputError("Empty input is not a supported target")

        status_match = _STATUS_ID_RE.search(candidate)
        if status_match:
            return TweetTarget(tweet_id=status_match.group(1))

        if _TWEET_ID_RE.match(candidate):
            return TweetTarget(tweet_id=candidate)

        handle = candidate[1:] if candidate.startswith("@") else candidate
        if _HANDLE_RE.match(handle):
            return UserTarget(screen_name=handle)

        raise UnsupportedInputError(
            f"Unsupported target input: {raw_input!r}"
        )

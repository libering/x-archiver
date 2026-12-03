"""Exception hierarchy for fail-fast error handling (R9, R10).

Every error raised by the X-Archiver core subclasses ``ArchiverError`` so a
caller can catch the whole family with a single ``except ArchiverError`` while
still discriminating specific failures when needed. The design mandates a
fail-fast strategy with no error-masking fallback other than the documented
batch-continue behavior (R10.4): these types exist to surface a precise,
loggable reason at the point of failure rather than to be swallowed.

The classes mirror the design's "Error Handling" section one-to-one. Each is a
distinct type (not merely a message) so single-target orchestration can log a
tailored reason and exit non-zero, and so unit tests can assert the exact
failure mode per FxEmbed response code and per input/cookie precondition.
"""


class ArchiverError(Exception):
    """Base class for every error raised by the X-Archiver core.

    Callers may catch this to handle any archiver failure uniformly; the
    concrete subclasses below identify the specific fail-fast condition.
    """


class UnsupportedInputError(ArchiverError):
    """Raised when a Target input matches no supported form (R2.3)."""


class PrivateTweetError(ArchiverError):
    """Raised when FxEmbed returns 401 PRIVATE_TWEET for a tweet (R9.2)."""


class TweetNotFoundError(ArchiverError):
    """Raised when FxEmbed returns 404 NOT_FOUND for a tweet (R9.3)."""


class DeletedTweetError(ArchiverError):
    """Raised when FxEmbed returns 404 with a null/tombstone tweet (R9.5)."""


class UnavailableTweetError(ArchiverError):
    """Raised when a tweet exists but cannot be shown (for example a suspended
    account), as reported by the ``reason`` of an FxEmbed tombstone."""


class ApiFailureError(ArchiverError):
    """Raised when FxEmbed returns 500 API_FAIL (upstream failure) (R9.4)."""


class MissingCookieError(ArchiverError):
    """Raised when a cookies.json file lacks ``auth_token`` or ``ct0`` (R5.3)."""


class CapabilityError(ArchiverError):
    """Raised when a backend is asked for a capability it lacks (R4.1).

    In login-free mode the FxEmbed backend has no timeline capability, so a
    timeline request raises this rather than crashing or failing silently.
    """


class UnsafeContentError(ArchiverError):
    """Raised when untrusted content fails a security guard (fail-fast).

    Covers two defense-in-depth checks on data that originates from an external
    API response (and is therefore untrusted): a Target component or media
    filename that would escape the output directory (path traversal), and a
    media URL whose scheme/host is not on the download allow-list (SSRF). The
    archiver refuses the operation rather than writing outside its output tree
    or fetching an attacker-chosen address.
    """

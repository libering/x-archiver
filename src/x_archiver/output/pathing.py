"""Per-target output subdirectory naming (DRY helper) (R1.2).

Every artifact for one Target is written into a single subdirectory named after
that Target: the tweet id for a ``TweetTarget`` or the screen name for a
``UserTarget`` (R1.2). Centralizing this rule here keeps one subdir per Target
and prevents each writer from re-deriving the path (single source of truth).
"""

import os

from x_archiver.output.safety import safe_path_component
from x_archiver.target_resolver import Target, TweetTarget, UserTarget


def target_subdir(base_dir: str, target: Target) -> str:
    """Return the per-target subdirectory path under ``base_dir`` (R1.2).

    ``<base>/<tweet_id>`` for a ``TweetTarget`` and ``<base>/<screen_name>``
    for a ``UserTarget``. The path is joined with ``os.path.join`` so it is
    correct on the host platform (Windows included). This helper only computes
    the path; creating the directory is the caller's / writer's job.
    """
    # Defense in depth: re-validate the component at the filesystem sink,
    # not trusting that TargetResolver sanitized it upstream.
    if isinstance(target, TweetTarget):
        return os.path.join(base_dir, safe_path_component(target.tweet_id))
    if isinstance(target, UserTarget):
        return os.path.join(base_dir, safe_path_component(target.screen_name))
    # Fail fast on an unknown Target shape rather than guessing a path (R10.4).
    raise TypeError(f"Unsupported target type: {type(target).__name__}")
